package main

import (
	"fmt"
	"net"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"strconv"
	"strings"
	"time"

	"meshgate/desktop/ui"
)

// Check е един ред от първата страница: какво е, има ли го и може ли да се сложи оттук.
type Check struct {
	ID    string `json:"id"`
	State string `json:"state"` // ok | missing | warn | fail
	Note  string `json:"note"`
	Fix   bool   `json:"fix"` // може да се инсталира оттук
	Block bool   `json:"block"`
}

const minBuild = 19045 // Windows 10 22H2; под него Docker Desktop не се инсталира

func ps(limit time.Duration, script string) (string, error) {
	return ui.Text(limit, "powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
		"[Console]::OutputEncoding=[Text.Encoding]::UTF8; "+script)
}

func dockerExe() string {
	if runtime.GOOS != "windows" {
		return "docker"
	}
	for _, p := range []string{
		filepath.Join(os.Getenv("ProgramFiles"), `Docker\Docker\resources\bin\docker.exe`),
		filepath.Join(os.Getenv("LOCALAPPDATA"), `Programs\DockerDesktop\resources\bin\docker.exe`),
	} {
		if _, err := os.Stat(p); err == nil {
			return p
		}
	}
	return "docker"
}

func desktopExe() string {
	for _, p := range []string{
		filepath.Join(os.Getenv("ProgramFiles"), `Docker\Docker\Docker Desktop.exe`),
		filepath.Join(os.Getenv("LOCALAPPDATA"), `Programs\DockerDesktop\Docker Desktop.exe`),
	} {
		if _, err := os.Stat(p); err == nil {
			return p
		}
	}
	return ""
}

func engineUp() bool {
	v, err := ui.Text(20*time.Second, dockerExe(), "info", "--format", "{{.ServerVersion}}")
	return err == nil && regexp.MustCompile(`^\d+\.`).MatchString(lastLine(v))
}

func lastLine(s string) string {
	l := strings.Split(strings.TrimSpace(s), "\n")
	return strings.TrimSpace(l[len(l)-1])
}

func portFree(p int) bool {
	c, err := net.DialTimeout("tcp", fmt.Sprintf("127.0.0.1:%d", p), 700*time.Millisecond)
	if err != nil {
		return true
	}
	c.Close()
	return false
}

// existing: MeshGate вече стои на този компютър — връща папката му и дали има негови данни.
func existing() (dir string, data bool) {
	d, err := ui.Text(20*time.Second, dockerExe(), "ps", "-a", "--filter", "label=com.docker.compose.project=meshgate",
		"--format", `{{.Label "com.docker.compose.project.working_dir"}}`)
	if err == nil {
		dir = lastLine(d)
	}
	v, err := ui.Text(20*time.Second, dockerExe(), "volume", "ls", "-q", "--filter", "name=meshgate_pg_data")
	return dir, err == nil && strings.Contains(v, "meshgate_pg_data")
}

func samePath(a, b string) bool {
	clean := func(s string) string {
		s = strings.ToLower(strings.ReplaceAll(filepath.Clean(s), `\`, "/"))
		return strings.TrimRight(s, "/")
	}
	return clean(a) == clean(b)
}

func checks(target string) []Check {
	var out []Check
	add := func(c Check) { out = append(out, c) }

	if runtime.GOOS == "windows" {
		info, _ := ps(60*time.Second, `$o=Get-CimInstance Win32_OperatingSystem; $c=Get-CimInstance Win32_ComputerSystem; $p=Get-CimInstance Win32_Processor | Select-Object -First 1; `+
			`"$($o.BuildNumber)|$([math]::Round($c.TotalPhysicalMemory/1GB))|$($c.HypervisorPresent -or $p.VirtualizationFirmwareEnabled)|$($o.Caption)|$($o.OSArchitecture)"`)
		f := strings.Split(lastLine(info), "|")
		for len(f) < 5 {
			f = append(f, "")
		}
		b, _ := strconv.Atoi(f[0])
		add(Check{ID: "windows", State: pick(b >= minBuild, "ok", "fail"), Note: strings.TrimSpace(f[3] + " " + f[4]), Block: b < minBuild})
		gb, _ := strconv.Atoi(f[1])
		add(Check{ID: "memory", State: pick(gb >= 7, "ok", "warn"), Note: f[1] + " GB"})
		add(Check{ID: "virtual", State: pick(f[2] == "True", "ok", "fail"), Block: f[2] != "True"})
		drive := filepath.VolumeName(target)
		if len(drive) == 2 {
			free, _ := ps(30*time.Second, fmt.Sprintf(`[math]::Floor((Get-PSDrive -Name '%s').Free/1GB)`, drive[:1]))
			n, err := strconv.Atoi(lastLine(free))
			add(Check{ID: "disk", State: pick(err == nil && n >= 15, "ok", pick(err == nil && n >= 6, "warn", "fail")), Note: fmt.Sprintf("%s %d GB", drive, n), Block: err != nil || n < 6})
		}
		_, werr := ui.Text(40*time.Second, "wsl", "--version")
		add(Check{ID: "wsl", State: pick(werr == nil, "ok", "missing"), Fix: werr != nil})
		has := desktopExe() != ""
		add(Check{ID: "docker", State: pick(has, "ok", "missing"), Fix: !has})
		if has {
			up := engineUp()
			add(Check{ID: "engine", State: pick(up, "ok", "missing"), Fix: !up})
		}
	} else {
		add(Check{ID: "docker", State: pick(engineUp(), "ok", "fail"), Block: !engineUp()})
	}

	dir, data := "", false
	if engineUp() {
		dir, data = existing()
	}
	mine := dir != "" && samePath(dir, filepath.Join(target, "deploy"))
	switch {
	case dir != "" && !mine:
		add(Check{ID: "other", State: "fail", Note: dir, Block: true})
	case dir == "" && data:
		add(Check{ID: "leftover", State: "fail", Block: true})
	}
	if !mine && dir == "" {
		var busy []string
		for _, p := range []int{80, 1883, 8977} {
			if !portFree(p) {
				busy = append(busy, strconv.Itoa(p))
			}
		}
		add(Check{ID: "ports", State: pick(len(busy) == 0, "ok", "fail"), Note: strings.Join(busy, ", "), Block: len(busy) > 0})
	}
	return out
}

func pick(c bool, a, b string) string {
	if c {
		return a
	}
	return b
}
