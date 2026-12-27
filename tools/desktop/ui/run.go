package ui

import (
	"bufio"
	"context"
	"fmt"
	"io"
	"os"
	"os/exec"
	"strings"
	"time"
)

// Cmd е една команда със своя папка, среда и вход.
type Cmd struct {
	Dir   string
	Env   []string
	In    io.Reader
	Out   io.Writer // nil: в хода на работата
	Limit time.Duration
	Quiet bool
}

// Exec пуска програма; изходът влиза в хода на работата, последните редове — в грешката.
func (c Cmd) Exec(j *Job, name string, args ...string) error {
	if c.Limit == 0 {
		c.Limit = 40 * time.Minute
	}
	ctx, stop := context.WithTimeout(context.Background(), c.Limit)
	defer stop()
	cmd := exec.CommandContext(ctx, name, args...)
	Hide(cmd)
	cmd.Dir, cmd.Stdin = c.Dir, c.In
	cmd.Env = append(os.Environ(), c.Env...)
	pr, pw := io.Pipe()
	cmd.Stderr = pw
	if c.Out != nil {
		cmd.Stdout = c.Out
	} else {
		cmd.Stdout = pw
	}
	var tail []string
	done := make(chan struct{})
	go func() {
		defer close(done)
		sc := bufio.NewScanner(pr)
		sc.Buffer(make([]byte, 64<<10), 1<<20)
		for sc.Scan() {
			t := strings.TrimSpace(sc.Text())
			if t == "" {
				continue
			}
			tail = append(tail, t)
			if len(tail) > 6 {
				tail = tail[1:]
			}
			if j != nil && !c.Quiet {
				j.Println("  " + t)
			}
		}
		io.Copy(io.Discard, pr)
	}()
	err := cmd.Run()
	pw.Close()
	<-done
	if ctx.Err() != nil {
		return fmt.Errorf("%s: timeout", name)
	}
	if err != nil {
		return fmt.Errorf("%s: %w: %s", name, err, strings.Join(tail, " | "))
	}
	return nil
}

// Text пуска команда и връща изхода ѝ.
func Text(limit time.Duration, name string, args ...string) (string, error) {
	ctx, stop := context.WithTimeout(context.Background(), limit)
	defer stop()
	cmd := exec.CommandContext(ctx, name, args...)
	Hide(cmd)
	b, err := cmd.CombinedOutput()
	return strings.TrimSpace(strings.ReplaceAll(string(b), "\x00", "")), err
}

// StartDetached пуска програма, която остава и след нас.
func StartDetached(name string, args ...string) error {
	c := exec.Command(name, args...)
	if err := c.Start(); err != nil {
		return err
	}
	return c.Process.Release()
}
