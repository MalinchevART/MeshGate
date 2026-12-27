package ui

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
)

// Hide: помощните команди не отварят черни прозорци.
func Hide(c *exec.Cmd) {
	c.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000}
}

func openWindow(url string, w, h int) {
	for _, base := range []string{os.Getenv("ProgramFiles(x86)"), os.Getenv("ProgramFiles")} {
		p := filepath.Join(base, `Microsoft\Edge\Application\msedge.exe`)
		if _, err := os.Stat(p); err == nil {
			if exec.Command(p, "--app="+url, fmt.Sprintf("--window-size=%d,%d", w, h)).Start() == nil {
				return
			}
		}
	}
	OpenURL(url)
}

// OpenURL отваря адрес в браузъра на човека.
func OpenURL(url string) { _ = exec.Command("rundll32", "url.dll,FileProtocolHandler", url).Start() }
