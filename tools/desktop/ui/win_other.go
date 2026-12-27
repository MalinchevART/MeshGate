//go:build !windows

package ui

import "os/exec"

func Hide(c *exec.Cmd) {}

func openWindow(url string, w, h int) { OpenURL(url) }

func OpenURL(url string) { _ = exec.Command("xdg-open", url).Start() }
