// MeshGate-Export: цялата среда на този сървър в една папка, готова за друг компютър.
//
//	MeshGate-Export --repo <папката на MeshGate> --out <къде> [--setup <MeshGate-Setup.exe>] [--no-images]
//
// Нищо не спира и не променя: сървърът продължава да работи.
package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"meshgate/desktop/ui"
)

var job ui.Job

const docker = "docker"

func die(what string, err error) {
	fmt.Printf("[X] %s: %v\n", what, err)
	os.Exit(1)
}

func main() {
	repo := flag.String("repo", "", "")
	out := flag.String("out", "", "")
	setup := flag.String("setup", "", "")
	noImages := flag.Bool("no-images", false, "")
	flag.Parse()
	deploy := filepath.Join(*repo, "deploy")
	if _, err := os.Stat(filepath.Join(deploy, "docker-compose.yml")); err != nil {
		die("repo", err)
	}
	dir := filepath.Join(*out, "MeshGate-Export-"+time.Now().Format("2006-01-02_15-04"))
	data := filepath.Join(dir, "data")
	if err := os.MkdirAll(data, 0o755); err != nil {
		die("folder", err)
	}
	c := func(w io.Writer, args ...string) error {
		return ui.Cmd{Dir: deploy, Out: w}.Exec(&job, docker, append([]string{"compose"}, args...)...)
	}
	toFile := func(name string, args ...string) error {
		f, err := os.Create(filepath.Join(data, name))
		if err != nil {
			return err
		}
		if err := c(f, args...); err != nil {
			f.Close()
			return err
		}
		return f.Close()
	}

	fmt.Println("1/6 Database...")
	if err := toFile("db.dump", "exec", "-T", "postgres", "sh", "-c", `pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"`); err != nil {
		die("database", err)
	}
	f, err := os.Open(filepath.Join(data, "db.dump"))
	if err != nil {
		die("database", err)
	}
	var toc bytes.Buffer
	err = ui.Cmd{Dir: deploy, In: f, Out: &toc}.Exec(&job, docker, "compose", "exec", "-T", "postgres", "pg_restore", "--list")
	f.Close()
	if err != nil || !strings.Contains(toc.String(), "TABLE DATA public users") {
		die("database check", fmt.Errorf("%v", err))
	}

	fmt.Println("2/6 MQTT users and rights...")
	var ex bytes.Buffer
	if err := c(&ex, "exec", "-T", "emqx", "emqx", "ctl", "data", "export"); err != nil {
		die("mqtt", err)
	}
	m := regexp.MustCompile(`emqx-export-[0-9.\-]+tar\.gz`).FindString(ex.String())
	if m == "" {
		die("mqtt", fmt.Errorf("no archive name"))
	}
	in := "/opt/emqx/data/backup/" + m
	if err := toFile(m, "exec", "-T", "emqx", "cat", in); err != nil {
		die("mqtt", err)
	}
	_ = c(io.Discard, "exec", "-T", "emqx", "rm", "-f", in)

	fmt.Println("3/6 Settings...")
	if err := settings(filepath.Join(deploy, ".env"), filepath.Join(data, "server.env")); err != nil {
		die("settings", err)
	}

	fmt.Println("4/6 Code...")
	if err := zipCode(*repo, filepath.Join(data, "code.zip")); err != nil {
		die("code", err)
	}

	images := !*noImages
	if images {
		fmt.Println("5/6 Program images (about 1 GB, a few minutes)...")
		var l bytes.Buffer
		if err := c(&l, "config", "--images", "traefik", "emqx", "postgres", "api", "web", "center-ui"); err != nil {
			die("images", err)
		}
		args := append([]string{"save", "-o", filepath.Join(data, "images.tar")}, uniq(strings.Fields(l.String()))...)
		if err := (ui.Cmd{}).Exec(&job, docker, args...); err != nil {
			die("images", err)
		}
	} else {
		fmt.Println("5/6 Program images: skipped, they will be built on the new computer")
	}

	fmt.Println("6/6 Checksums...")
	ver := ""
	if b, err := os.ReadFile(filepath.Join(*repo, "apps/api/app/version.py")); err == nil {
		if x := regexp.MustCompile(`VERSION = "([^"]+)"`).FindSubmatch(b); x != nil {
			ver = string(x[1])
		}
	}
	info := map[string]any{"product": "meshgate", "version": ver, "instance": "main", "at": time.Now().Format(time.RFC3339), "images": images}
	if *setup != "" {
		if err := copyFile(*setup, filepath.Join(dir, "MeshGate-DevOps-Setup.exe")); err != nil {
			die("setup", err)
		}
	}
	sums := map[string]string{}
	ents, _ := os.ReadDir(data)
	for _, e := range ents {
		s, err := sum(filepath.Join(data, e.Name()))
		if err != nil {
			die("checksums", err)
		}
		sums[e.Name()] = s
		st, _ := e.Info()
		fmt.Printf("   %-52s %8.1f MB\n", e.Name(), float64(st.Size())/1e6)
	}
	info["sha256"] = sums
	b, _ := json.MarshalIndent(info, "", " ")
	if err := os.WriteFile(filepath.Join(data, "info.json"), b, 0o644); err != nil {
		die("info", err)
	}
	fmt.Println("[OK] " + dir)
}

// settings: само нужното за копието. Ключът на тайните е вътре — без него паролите на мостовете не се четат.
func settings(from, to string) error {
	b, err := os.ReadFile(from)
	if err != nil {
		return err
	}
	keep := regexp.MustCompile(`^(MESHGATE_SECRET_KEY|RETENTION_\w+|SMTP_\w+|PG_\w+|MESHGATE_PROFILE|MESHGATE_MQUEUE_LEN|MESHGATE_EMQX_MAX_\w+|TZ)=`)
	var sb strings.Builder
	sb.WriteString("# SECRET: whoever has this file and db.dump can read the passwords inside. Own computers only.\n")
	for _, l := range strings.Split(string(b), "\n") {
		if l = strings.TrimSpace(l); keep.MatchString(l) {
			sb.WriteString(l + "\n")
		}
	}
	return os.WriteFile(to, []byte(sb.String()), 0o600)
}

var skipDirs = map[string]bool{".git": true, "node_modules": true, "dist": true, "backups": true, "__pycache__": true, ".pytest_cache": true, "coverage": true}

func zipCode(repo, to string) error {
	w, err := os.Create(to)
	if err != nil {
		return err
	}
	z := zip.NewWriter(w)
	err = filepath.WalkDir(repo, func(p string, d os.DirEntry, err error) error {
		if err != nil {
			return err
		}
		rel, _ := filepath.Rel(repo, p)
		rel = filepath.ToSlash(rel)
		if d.IsDir() {
			if skipDirs[d.Name()] {
				return filepath.SkipDir
			}
			return nil
		}
		if !d.Type().IsRegular() || strings.HasPrefix(d.Name(), ".env") || strings.HasSuffix(d.Name(), ".dump") || strings.HasSuffix(d.Name(), ".env") && !strings.Contains(rel, "profiles/") {
			return nil
		}
		f, err := z.Create(rel)
		if err != nil {
			return err
		}
		r, err := os.Open(p)
		if err != nil {
			return err
		}
		defer r.Close()
		_, err = io.Copy(f, r)
		return err
	})
	if err != nil {
		return err
	}
	if err := z.Close(); err != nil {
		return err
	}
	return w.Close()
}

func uniq(in []string) []string {
	seen, out := map[string]bool{}, []string{}
	for _, s := range in {
		if !seen[s] {
			seen[s] = true
			out = append(out, s)
		}
	}
	return out
}

func copyFile(a, b string) error {
	r, err := os.Open(a)
	if err != nil {
		return err
	}
	defer r.Close()
	w, err := os.Create(b)
	if err != nil {
		return err
	}
	if _, err := io.Copy(w, r); err != nil {
		w.Close()
		return err
	}
	return w.Close()
}

func sum(p string) (string, error) {
	f, err := os.Open(p)
	if err != nil {
		return "", err
	}
	defer f.Close()
	h := sha256.New()
	if _, err := io.Copy(h, f); err != nil {
		return "", err
	}
	return hex.EncodeToString(h.Sum(nil)), nil
}
