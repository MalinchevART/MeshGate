// Package ui: прозорецът на програмите — страница в Edge без рамка, която говори само с този процес.
package ui

import (
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"net"
	"net/http"
	"os"
	"strings"
	"sync"
	"time"
)

// Step е един ред от списъка: какво, докъде е и защо.
type Step struct {
	ID    string `json:"id"`
	State string `json:"state"` // wait | run | ok | warn | fail | skip
	Note  string `json:"note,omitempty"`
}

// Job пази хода на работата; страницата го чете на секунда.
type Job struct {
	mu      sync.Mutex
	Steps   []Step   `json:"steps"`
	Log     []string `json:"log"`
	Running bool     `json:"running"`
	Done    bool     `json:"done"`
	Error   string   `json:"error,omitempty"`
	file    *os.File
}

func (j *Job) Begin(ids ...string) bool {
	j.mu.Lock()
	defer j.mu.Unlock()
	if j.Running {
		return false
	}
	j.Steps, j.Log, j.Done, j.Error, j.Running = nil, nil, false, "", true
	for _, id := range ids {
		j.Steps = append(j.Steps, Step{ID: id, State: "wait"})
	}
	return true
}

func (j *Job) Set(id, state, note string) {
	j.mu.Lock()
	defer j.mu.Unlock()
	for i := range j.Steps {
		if j.Steps[i].ID == id {
			j.Steps[i].State, j.Steps[i].Note = state, note
			j.line(fmt.Sprintf("[%s] %s %s", id, state, note))
			return
		}
	}
	j.Steps = append(j.Steps, Step{id, state, note})
}

// LogTo: същият ход и във файл.
func (j *Job) LogTo(path string) {
	f, err := os.OpenFile(path, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o600)
	if err == nil {
		j.mu.Lock()
		j.file = f
		j.mu.Unlock()
	}
}

func (j *Job) line(s string) {
	j.Log = append(j.Log, s)
	if len(j.Log) > 400 {
		j.Log = j.Log[len(j.Log)-400:]
	}
	if j.file != nil {
		fmt.Fprintln(j.file, time.Now().Format("15:04:05"), s)
	}
}

func (j *Job) Println(s string) {
	j.mu.Lock()
	j.line(strings.TrimRight(s, "\r\n "))
	j.mu.Unlock()
}

func (j *Job) End(err error) {
	j.mu.Lock()
	defer j.mu.Unlock()
	j.Running, j.Done = false, err == nil
	if err != nil {
		j.Error = err.Error()
		j.line("ERROR " + j.Error)
	}
}

func (j *Job) JSON() []byte {
	j.mu.Lock()
	defer j.mu.Unlock()
	b, _ := json.Marshal(j)
	return b
}

func (j *Job) Busy() bool { j.mu.Lock(); defer j.mu.Unlock(); return j.Running }

// Handler получава разчетеното тяло и връща отговор за страницата.
type Handler func(body map[string]any) (any, error)

// Run отваря прозореца и чака, докато го затворят. Слуша само на 127.0.0.1, с таен път за всяко пускане.
func Run(page []byte, job *Job, api map[string]Handler, w, h int) error {
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return err
	}
	raw := make([]byte, 16)
	if _, err := rand.Read(raw); err != nil {
		return err
	}
	base := "/" + hex.EncodeToString(raw) + "/"
	host := ln.Addr().String()
	last := time.Now()
	var mu sync.Mutex
	mux := http.NewServeMux()
	mux.HandleFunc(base, func(rw http.ResponseWriter, r *http.Request) {
		if r.Host != host {
			http.Error(rw, "host", http.StatusForbidden)
			return
		}
		mu.Lock()
		last = time.Now()
		mu.Unlock()
		name := strings.TrimPrefix(r.URL.Path, base)
		rw.Header().Set("Cache-Control", "no-store")
		switch {
		case name == "":
			rw.Header().Set("Content-Type", "text/html; charset=utf-8")
			rw.Write(page)
		case name == "job":
			rw.Header().Set("Content-Type", "application/json")
			rw.Write(job.JSON())
		case api[name] != nil && r.Method == http.MethodPost:
			body := map[string]any{}
			_ = json.NewDecoder(http.MaxBytesReader(rw, r.Body, 1<<20)).Decode(&body)
			out, err := api[name](body)
			rw.Header().Set("Content-Type", "application/json")
			if err != nil {
				rw.WriteHeader(http.StatusBadRequest)
				json.NewEncoder(rw).Encode(map[string]string{"error": err.Error()})
				return
			}
			json.NewEncoder(rw).Encode(out)
		default:
			http.NotFound(rw, r)
		}
	})
	go http.Serve(ln, mux)
	url := "http://" + host + base
	if os.Getenv("MG_NO_WINDOW") != "" {
		fmt.Println(url)
	} else {
		openWindow(url, w, h)
	}
	for {
		time.Sleep(2 * time.Second)
		mu.Lock()
		idle := time.Since(last)
		mu.Unlock()
		if idle > 90*time.Second && !job.Busy() {
			return nil
		}
	}
}

// Str чете текст от тялото.
func Str(b map[string]any, k string) string { s, _ := b[k].(string); return strings.TrimSpace(s) }

// Bool чете отметка от тялото.
func Bool(b map[string]any, k string) bool { v, _ := b[k].(bool); return v }
