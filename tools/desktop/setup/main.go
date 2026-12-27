// MeshGate-Setup: проверява компютъра, казва какво липсва и за какво е, инсталира го след „да“ и вдига сървъра.
// Ако до него има папка data (експорт на друг сървър) — разгръща копие на онази среда с нова самоличност.
package main

import (
	"archive/zip"
	"bytes"
	"crypto/rand"
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"strings"
	"time"

	"meshgate/desktop/ui"
)

//go:embed page.html
var page []byte

//go:embed payload.zip
var payload []byte

// Version се слага при сглобяване (-X main.Version=…).
var Version = "dev"

var job ui.Job

type exportInfo struct {
	Product  string            `json:"product"`
	Version  string            `json:"version"`
	Commit   string            `json:"commit"`
	Instance string            `json:"instance"`
	At       string            `json:"at"`
	Images   bool              `json:"images"`
	Sums     map[string]string `json:"sha256"`
}

func dataDir() string {
	if d := os.Getenv("MG_DATA_DIR"); d != "" {
		return d
	}
	exe, err := os.Executable()
	if err != nil {
		return "data"
	}
	return filepath.Join(filepath.Dir(exe), "data")
}

func loadExport() *exportInfo {
	b, err := os.ReadFile(filepath.Join(dataDir(), "info.json"))
	if err != nil {
		return nil
	}
	var i exportInfo
	if json.Unmarshal(b, &i) != nil || i.Product != "meshgate" {
		return nil
	}
	return &i
}

func defaultTarget() string {
	if runtime.GOOS != "windows" {
		return "/opt/meshgate"
	}
	if st, err := os.Stat(`D:\`); err == nil && st.IsDir() {
		if out, err := ps(20*time.Second, `(Get-Volume -DriveLetter D).DriveType`); err == nil && lastLine(out) == "Fixed" {
			return `D:\MeshGate`
		}
	}
	return `C:\MeshGate`
}

var safeTarget = regexp.MustCompile(`^(?:[A-Za-z]:\\|/)[^<>"|?*%&^!]+$`)
var badShown = regexp.MustCompile(`[^\p{L}\p{N} _.-]+`)
var badName = regexp.MustCompile(`[^a-z0-9-]+`)

func main() {
	api := map[string]ui.Handler{
		"start": func(map[string]any) (any, error) {
			return map[string]any{"version": Version, "target": defaultTarget(), "export": loadExport()}, nil
		},
		"checks": func(b map[string]any) (any, error) {
			t := ui.Str(b, "target")
			if !safeTarget.MatchString(t) {
				return nil, errors.New("folder")
			}
			return checks(t), nil
		},
		"fix": func(b map[string]any) (any, error) {
			if !job.Begin() {
				return nil, errors.New("busy")
			}
			go func() { job.End(fix()) }()
			return true, nil
		},
		"install": func(b map[string]any) (any, error) {
			name := strings.TrimSpace(badShown.ReplaceAllString(ui.Str(b, "instance"), ""))
			o := options{target: ui.Str(b, "target"), name: name, instance: badName.ReplaceAllString(strings.ToLower(ui.Str(b, "instance")), "-"),
				bridges: ui.Bool(b, "bridges"), notify: ui.Bool(b, "notify"), export: loadExport()}
			if !safeTarget.MatchString(o.target) {
				return nil, errors.New("folder")
			}
			if o.instance = strings.Trim(o.instance, "-"); o.instance == "" {
				o.instance = "main"
			}
			// копие никога не носи самоличността на стария сървър, каквото и име да е написано
			if o.export != nil && (o.instance == "main" || o.instance == o.export.Instance) {
				o.instance = "srv-" + secret(3)
			}
			for _, c := range checks(o.target) {
				if c.Block || c.State == "missing" {
					return nil, errors.New("check:" + c.ID)
				}
			}
			if !job.Begin() {
				return nil, errors.New("busy")
			}
			go func() { job.End(install(o)) }()
			return true, nil
		},
		"open": func(map[string]any) (any, error) {
			// чиста инсталация: след входа се отваря „Първи старт“
			if loadExport() == nil {
				ui.OpenURL("http://localhost/start")
			} else {
				ui.OpenURL("http://localhost/")
			}
			return true, nil
		},
	}
	if err := ui.Run(page, &job, api, 1280, 940); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

/* ---------- липсващите програми ---------- */

func fix() error {
	if runtime.GOOS != "windows" {
		return errors.New("windows only")
	}
	if _, err := ui.Text(40*time.Second, "wsl", "--version"); err != nil {
		job.Set("wsl", "run", "")
		// с права на администратор: Windows сам пита човека
		_, err := ps(20*time.Minute, `$p=Start-Process wsl.exe -ArgumentList '--install','--no-distribution' -Verb RunAs -Wait -PassThru; exit $p.ExitCode`)
		if _, e2 := ui.Text(40*time.Second, "wsl", "--version"); e2 != nil {
			job.Set("wsl", "warn", "restart")
			if err != nil {
				return fmt.Errorf("wsl: %w", err)
			}
			return errors.New("restart")
		}
		job.Set("wsl", "ok", "")
	}
	if desktopExe() == "" {
		job.Set("docker", "run", "")
		var err error
		if _, e := ui.Text(20*time.Second, "winget", "--version"); e == nil {
			err = ui.Cmd{}.Exec(&job, "winget", "install", "--id", "Docker.DockerDesktop", "-e", "--accept-package-agreements",
				"--accept-source-agreements", "--silent", "--disable-interactivity")
		} else {
			err = errors.New("winget")
		}
		if desktopExe() == "" {
			job.Set("docker", "fail", "")
			return fmt.Errorf("docker: %v", err)
		}
		job.Set("docker", "ok", "")
	}
	if !engineUp() {
		job.Set("engine", "run", "")
		if err := ui.StartDetached(desktopExe()); err != nil {
			return fmt.Errorf("engine: %w", err)
		}
		for i := 0; i < 72 && !engineUp(); i++ {
			time.Sleep(5 * time.Second)
		}
		if !engineUp() {
			job.Set("engine", "fail", "")
			return errors.New("engine")
		}
		job.Set("engine", "ok", "")
	}
	return nil
}

/* ---------- инсталацията ---------- */

type options struct {
	target, instance, name string
	bridges, notify        bool
	export                 *exportInfo
}

func step(id string, f func() error) error {
	job.Set(id, "run", "")
	if err := f(); err != nil {
		job.Set(id, "fail", "")
		return fmt.Errorf("%s: %w", id, err)
	}
	job.Set(id, "ok", "")
	return nil
}

func install(o options) error {
	deploy := filepath.Join(o.target, "deploy")
	envFile := filepath.Join(deploy, ".env")
	_, err := os.Stat(envFile)
	update := err == nil
	marker := filepath.Join(o.target, ".copy-unfinished")
	if _, err := os.Stat(marker); err == nil {
		update = false // копието е прекъснато по средата: почва се пак, с вече създадените тайни
	}
	if update && o.export != nil {
		return errors.New("has-data")
	}
	compose := func(args ...string) error {
		return ui.Cmd{Dir: deploy}.Exec(&job, dockerExe(), append([]string{"compose"}, args...)...)
	}
	if err := os.MkdirAll(filepath.Join(deploy, "backups"), 0o755); err != nil {
		return err
	}
	job.LogTo(filepath.Join(o.target, "setup.log"))

	if err := step("files", func() error {
		if o.export != nil {
			if err := verify(o.export); err != nil {
				return err
			}
		}
		return unpack(o, o.target)
	}); err != nil {
		return err
	}
	if err := step("secrets", func() error { return writeEnv(envFile, o) }); err != nil {
		return err
	}
	if o.export != nil && o.export.Images {
		if err := step("images", func() error {
			return ui.Cmd{}.Exec(&job, dockerExe(), "load", "-i", filepath.Join(dataDir(), "images.tar"))
		}); err != nil {
			return err
		}
	} else if err := step("images", func() error { return compose("build", "emqx", "api", "web", "center-ui") }); err != nil {
		return err
	}

	if o.export != nil {
		if err := os.WriteFile(marker, []byte("1"), 0o600); err != nil {
			return err
		}
		if err := copyEnvironment(o, deploy, compose); err != nil {
			return err
		}
	}
	if err := step("start", func() error { return compose("up", "-d", "--no-build") }); err != nil {
		return err
	}
	if err := step("health", health); err != nil {
		return err
	}
	_ = os.Remove(marker)
	return nil
}

func copyEnvironment(o options, deploy string, compose func(...string) error) error {
	d := dataDir()
	if err := step("database", func() error {
		if err := compose("up", "-d", "--no-build", "--wait", "postgres", "emqx"); err != nil {
			return err
		}
		sh := func(script string, in io.Reader) error {
			return ui.Cmd{Dir: deploy, In: in}.Exec(&job, dockerExe(), "compose", "exec", "-T", "postgres", "sh", "-c", script)
		}
		if err := sh(`dropdb --force --if-exists -U "$POSTGRES_USER" "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"`, nil); err != nil {
			return err
		}
		f, err := os.Open(filepath.Join(d, "db.dump"))
		if err != nil {
			return err
		}
		defer f.Close()
		return sh(`pg_restore --exit-on-error --single-transaction --no-owner --no-privileges -U "$POSTGRES_USER" -d "$POSTGRES_DB"`, f)
	}); err != nil {
		return err
	}
	if err := step("mqtt", func() error {
		m, _ := filepath.Glob(filepath.Join(d, "emqx-export-*.tar.gz"))
		if len(m) == 0 {
			job.Println("no emqx export")
			return nil
		}
		in := "/opt/emqx/data/backup/" + filepath.Base(m[0])
		if err := compose("exec", "-T", "emqx", "mkdir", "-p", "/opt/emqx/data/backup"); err != nil {
			return err
		}
		if err := compose("cp", m[0], "emqx:"+in); err != nil {
			return err
		}
		if err := compose("exec", "-T", "-u", "root", "emqx", "chmod", "644", in); err != nil {
			return err
		}
		var out bytes.Buffer
		if err := (ui.Cmd{Dir: deploy, Out: &out}).Exec(&job, dockerExe(), "compose", "exec", "-T", "emqx", "emqx", "ctl", "data", "import", in); err != nil {
			return err
		}
		if !strings.Contains(out.String(), "imported successfully") {
			return errors.New(lastLine(out.String()))
		}
		// внасянето връща старата парола на служебния вход — слага се новата; подава се през средата, не на командния ред
		return ui.Cmd{Dir: deploy, Quiet: true}.Exec(&job, dockerExe(), "compose", "exec", "-T", "emqx", "sh", "-c",
			`emqx ctl admins passwd admin "$EMQX_DASHBOARD__DEFAULT_PASSWORD"`)
	}); err != nil {
		return err
	}
	return step("identity", func() error {
		old := readEnv(filepath.Join(d, "server.env"))["MESHGATE_SECRET_KEY"]
		return ui.Cmd{Dir: deploy, Env: []string{"MESHGATE_OLD_SECRET_KEY=" + old}}.Exec(&job, dockerExe(), "compose", "run", "--rm", "--no-deps", "-T",
			"-e", "MESHGATE_OLD_SECRET_KEY", "api", "python", "-m", "app.transfer", "adopt", "--bridges", pick(o.bridges, "on", "off"), "--notify", pick(o.notify, "on", "off"))
	})
}

func health() error {
	cl := http.Client{Timeout: 4 * time.Second}
	for i := 0; i < 90; i++ {
		if r, err := cl.Get("http://localhost/api/v1/system/health"); err == nil {
			b, _ := io.ReadAll(io.LimitReader(r.Body, 1<<16))
			r.Body.Close()
			if r.StatusCode == 200 && regexp.MustCompile(`"status": *"(ok|degraded)"`).Match(b) {
				return nil
			}
		}
		time.Sleep(4 * time.Second)
	}
	return errors.New("no answer")
}

// verify: пренесената папка цяла ли е (флашка, мрежа) — преди да се пипне каквото и да е.
func verify(e *exportInfo) error {
	for name, want := range e.Sums {
		f, err := os.Open(filepath.Join(dataDir(), filepath.Base(name)))
		if err != nil {
			return errors.New("damaged " + name)
		}
		h := sha256.New()
		_, err = io.Copy(h, f)
		f.Close()
		if err != nil || hex.EncodeToString(h.Sum(nil)) != want {
			return errors.New("damaged " + name)
		}
	}
	return nil
}

// unpack слага кода: от експорта (същият код като на стария сървър) или вградения.
func unpack(o options, target string) error {
	src := payload
	if o.export != nil {
		if b, err := os.ReadFile(filepath.Join(dataDir(), "code.zip")); err == nil {
			src = b
		}
	}
	zr, err := zip.NewReader(bytes.NewReader(src), int64(len(src)))
	if err != nil {
		return err
	}
	n := 0
	for _, f := range zr.File {
		if !filepath.IsLocal(f.Name) {
			return fmt.Errorf("bad path %q", f.Name)
		}
		p := filepath.Join(target, filepath.FromSlash(f.Name))
		if f.FileInfo().IsDir() {
			if err := os.MkdirAll(p, 0o755); err != nil {
				return err
			}
			continue
		}
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			return err
		}
		if err := writeZipFile(f, p); err != nil {
			return err
		}
		n++
	}
	if n < 50 {
		return errors.New("empty package")
	}
	job.Println(fmt.Sprintf("  %d files", n))
	return nil
}

func writeZipFile(f *zip.File, p string) error {
	r, err := f.Open()
	if err != nil {
		return err
	}
	defer r.Close()
	w, err := os.Create(p)
	if err != nil {
		return err
	}
	if _, err = io.Copy(w, r); err != nil {
		w.Close()
		return err
	}
	return w.Close()
}

/* ---------- deploy/.env ---------- */

func secret(n int) string {
	b := make([]byte, n)
	if _, err := rand.Read(b); err != nil {
		panic(err)
	}
	return hex.EncodeToString(b)
}

func readEnv(path string) map[string]string {
	out := map[string]string{}
	b, err := os.ReadFile(path)
	if err != nil {
		return out
	}
	for _, l := range strings.Split(string(b), "\n") {
		l = strings.TrimSpace(l)
		if k, v, ok := strings.Cut(l, "="); ok && !strings.HasPrefix(l, "#") {
			out[k] = v
		}
	}
	return out
}

// carried: настройките, които копието взима от стария сървър. Паролите и ключовете са винаги нови.
var carried = regexp.MustCompile(`^(RETENTION_|SMTP_|PG_[A-Z]|MESHGATE_PROFILE$|MESHGATE_MQUEUE_LEN$|MESHGATE_EMQX_MAX_|TZ$)`)

func writeEnv(path string, o options) error {
	if _, err := os.Stat(path); err == nil {
		job.Println("  .env: kept")
		return nil
	}
	kv := [][2]string{
		{"POSTGRES_USER", "meshgate"}, {"POSTGRES_PASSWORD", secret(18)}, {"POSTGRES_DB", "meshgate"},
		{"MESHGATE_SECRET_KEY", secret(32)}, {"MESHGATE_ADMIN_USER", "admin"}, {"MESHGATE_ADMIN_PASSWORD", "admin"},
		{"MESHGATE_INSTANCE", o.instance}, {"MESHGATE_SERVER_NAME", o.name},
		{"EMQX_DASHBOARD_PASSWORD", secret(16)}, {"EMQX_INGEST_USER", "meshgate-ingest"}, {"EMQX_INGEST_PASSWORD", secret(18)},
		
		{"N8N_ENCRYPTION_KEY", secret(32)}, {"N8N_DB_PASSWORD", secret(18)},
		{"GRAFANA_ADMIN_PASSWORD", secret(12)}, {"MESHGATE_METRICS_TOKEN", secret(24)},
		{"MESHGATE_PUBLIC_URL", "http://localhost"}, {"MESHGATE_PUBLIC_HOST", "localhost"},
		{"CENTER_DEPLOYER_TOKEN", secret(24)}, {"MESHGATE_HOST_DEPLOY_DIR", ""},
	}
	var sb strings.Builder
	sb.WriteString("# MeshGate " + Version + " - generated by MeshGate-Setup. Do not share this file.\n")
	for _, p := range kv {
		sb.WriteString(p[0] + "=" + p[1] + "\n")
	}
	if o.export != nil {
		old := readEnv(filepath.Join(dataDir(), "server.env"))
		for k, v := range old {
			if carried.MatchString(k) {
				sb.WriteString(k + "=" + v + "\n")
			}
		}
	}
	return os.WriteFile(path, []byte(sb.String()), 0o600)
}
