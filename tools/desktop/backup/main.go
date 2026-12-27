// MeshGate-Backup: ръчен бекъп на сървър от друг компютър. Влиза с потребител и парола на администратор,
// сваля избраното в папка тук и проверява, че файловете са цели.
package main

import (
	"bytes"
	"crypto/sha256"
	"crypto/tls"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/cookiejar"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"meshgate/desktop/ui"
)

//go:embed page.html
var page []byte

var Version = "dev"
var job ui.Job

type client struct {
	base string
	http *http.Client
}

func (c *client) do(method, path string, body any) (*http.Response, error) {
	var r io.Reader
	if body != nil {
		b, _ := json.Marshal(body)
		r = bytes.NewReader(b)
	}
	q, err := http.NewRequest(method, c.base+"/api"+path, r)
	if err != nil {
		return nil, err
	}
	q.Header.Set("Content-Type", "application/json")
	res, err := c.http.Do(q)
	if err != nil {
		return nil, err
	}
	if res.StatusCode >= 400 {
		b, _ := io.ReadAll(io.LimitReader(res.Body, 4096))
		res.Body.Close()
		var e struct{ Error struct{ Message string } }
		_ = json.Unmarshal(b, &e)
		return nil, fmt.Errorf("%d %s", res.StatusCode, e.Error.Message)
	}
	return res, nil
}

func (c *client) data(method, path string, body, into any) error {
	r, err := c.do(method, path, body)
	if err != nil {
		return err
	}
	defer r.Body.Close()
	return json.NewDecoder(r.Body).Decode(&struct {
		Data any `json:"data"`
	}{into})
}

// connect: адресът може да е IP, име или пълен адрес. Без изписан протокол се пробва първо https.
func connect(addr, user, pass string) (*client, error) {
	addr = strings.TrimRight(strings.TrimSpace(addr), "/")
	if !regexp.MustCompile(`^(https?://)?[A-Za-z0-9.\-\[\]:]+$`).MatchString(addr) {
		return nil, errors.New("address")
	}
	bases := []string{addr}
	if !strings.HasPrefix(addr, "http") {
		bases = []string{"https://" + addr, "http://" + addr}
	}
	var last error
	for _, b := range bases {
		jar, _ := cookiejar.New(nil)
		c := &client{b, &http.Client{Jar: jar, Transport: &http.Transport{Proxy: http.ProxyFromEnvironment, ResponseHeaderTimeout: 30 * time.Minute,
			TLSClientConfig: &tls.Config{MinVersion: tls.VersionTLS12}, TLSHandshakeTimeout: 6 * time.Second}}}
		probe := *c.http
		probe.Timeout = 8 * time.Second
		r, err := probe.Get(b + "/api/v1/system/health")
		if err != nil {
			last = errors.New("unreachable")
			// грешен сертификат не се заобикаля тихо
			var ce *tls.CertificateVerificationError
			if errors.As(err, &ce) {
				return nil, errors.New("certificate")
			}
			continue
		}
		r.Body.Close()
		if r.StatusCode != 200 {
			last = errors.New("not-meshgate")
			continue
		}
		res, err := c.do("POST", "/v1/auth/login", map[string]string{"username": user, "password": pass})
		if err != nil {
			return nil, errors.New("login")
		}
		res.Body.Close()
		return c, nil
	}
	return nil, last
}

func main() {
	home, _ := os.UserHomeDir()
	api := map[string]ui.Handler{
		"start": func(map[string]any) (any, error) {
			return map[string]any{"version": Version, "folder": filepath.Join(home, "Documents", "MeshGate-Backup")}, nil
		},
		"backup": func(b map[string]any) (any, error) {
			var ids []string
			for _, k := range []string{"db", "settings", "mqtt"} {
				if ui.Bool(b, k) {
					ids = append(ids, k)
				}
			}
			if len(ids) == 0 {
				return nil, errors.New("nothing")
			}
			if !job.Begin(append([]string{"connect"}, ids...)...) {
				return nil, errors.New("busy")
			}
			go func() {
				job.End(run(ui.Str(b, "address"), ui.Str(b, "user"), fmt.Sprint(b["password"]), ui.Str(b, "folder"), ids))
			}()
			return true, nil
		},
	}
	if err := ui.Run(page, &job, api, 1100, 900); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

func run(addr, user, pass, folder string, ids []string) error {
	job.Set("connect", "run", "")
	c, err := connect(addr, user, pass)
	if err != nil {
		job.Set("connect", "fail", err.Error())
		return err
	}
	defer func() {
		if r, err := c.do("POST", "/v1/auth/logout", nil); err == nil {
			r.Body.Close()
		}
	}()
	job.Set("connect", "ok", c.base)
	name := regexp.MustCompile(`[^A-Za-z0-9.\-]+`).ReplaceAllString(strings.TrimPrefix(strings.TrimPrefix(c.base, "https://"), "http://"), "_")
	dir := filepath.Join(folder, name+"_"+time.Now().Format("2006-01-02_15-04-05"))
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return err
	}
	files := map[string]string{}
	var failed []string
	for _, id := range ids {
		job.Set(id, "run", "")
		f, n, sum, err := get(c, id, dir)
		if err != nil {
			job.Set(id, "fail", err.Error())
			failed = append(failed, id)
			continue
		}
		files[f] = sum
		job.Set(id, "ok", fmt.Sprintf("%s · %.1f MB", f, float64(n)/1e6))
	}
	b, _ := json.MarshalIndent(map[string]any{"product": "meshgate", "server": c.base, "at": time.Now().Format(time.RFC3339), "sha256": files}, "", " ")
	if err := os.WriteFile(filepath.Join(dir, "backup.json"), b, 0o600); err != nil {
		return err
	}
	job.Set("folder", "ok", dir)
	if len(failed) > 0 {
		return errors.New("partial")
	}
	return nil
}

func get(c *client, id, dir string) (string, int64, string, error) {
	switch id {
	case "db":
		var r struct {
			File, Mode string
			OK         bool
			Bytes      int64
		}
		if err := c.data("POST", "/v1/admin/backup", map[string]any{}, &r); err != nil {
			return "", 0, "", err
		}
		if r.Mode != "api" || !r.OK {
			return "", 0, "", errors.New("the server could not make or verify the archive")
		}
		f := r.File[strings.LastIndexAny(r.File, `/\`)+1:]
		res, err := c.do("GET", "/v1/admin/backup/file/"+f, nil)
		if err != nil {
			return "", 0, "", err
		}
		n, s, err := save(res, filepath.Join(dir, f))
		if err == nil && n != r.Bytes {
			err = fmt.Errorf("%d of %d bytes", n, r.Bytes)
		}
		return f, n, s, err
	case "settings":
		res, err := c.do("GET", "/v1/profiles/settings-pack/export", nil)
		if err != nil {
			return "", 0, "", err
		}
		n, s, err := save(res, filepath.Join(dir, "settings.json"))
		return "settings.json", n, s, err
	case "mqtt":
		res, err := c.do("POST", "/v1/admin/backup/mqtt", nil)
		if err != nil {
			return "", 0, "", err
		}
		f := regexp.MustCompile(`emqx-export-[0-9.\-]+tar\.gz`).FindString(res.Header.Get("Content-Disposition"))
		if f == "" {
			f = "emqx-export.tar.gz"
		}
		n, s, err := save(res, filepath.Join(dir, f))
		return f, n, s, err
	}
	return "", 0, "", errors.New("unknown")
}

func save(res *http.Response, path string) (int64, string, error) {
	defer res.Body.Close()
	f, err := os.OpenFile(path, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0o600)
	if err != nil {
		return 0, "", err
	}
	h := sha256.New()
	n, err := io.Copy(io.MultiWriter(f, h), res.Body)
	if e := f.Close(); err == nil {
		err = e
	}
	if err == nil && n == 0 {
		err = errors.New("empty file")
	}
	return n, hex.EncodeToString(h.Sum(nil)), err
}
