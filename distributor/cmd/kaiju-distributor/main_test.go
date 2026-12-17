package main

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"syscall"
	"testing"
	"time"

	"kaiju/distributor/internal/api"
)

type syncBuffer struct {
	mu  sync.Mutex
	buf bytes.Buffer
}

func (b *syncBuffer) Write(p []byte) (int, error) {
	b.mu.Lock()
	defer b.mu.Unlock()
	return b.buf.Write(p)
}

func (b *syncBuffer) String() string {
	b.mu.Lock()
	defer b.mu.Unlock()
	return b.buf.String()
}

var binPath string

func TestMain(m *testing.M) {
	tmp, err := os.MkdirTemp("", "kaiju-distributor-test-*")
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	binPath = filepath.Join(tmp, "kaiju-distributor")
	cmd := exec.Command("go", "build", "-o", binPath, ".")
	if out, err := cmd.CombinedOutput(); err != nil {
		fmt.Fprintf(os.Stderr, "build failed: %v\n%s", err, out)
		_ = os.RemoveAll(tmp)
		os.Exit(1)
	}
	code := m.Run()
	_ = os.RemoveAll(tmp)
	os.Exit(code)
}

func unixHTTPClient(sockPath string) *http.Client {
	return &http.Client{
		Transport: &http.Transport{
			DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
				var d net.Dialer
				return d.DialContext(ctx, "unix", sockPath)
			},
		},
	}
}

type startedProcess struct {
	cmd    *exec.Cmd
	stdin  io.WriteCloser
	stdout *bufio.Reader
	stderr *syncBuffer
	waited bool
}

func startDistributor(t *testing.T, sockPath string) *startedProcess {
	t.Helper()
	cmd := exec.Command(binPath,
		"-socket", sockPath,
		"-altmount", "127.0.0.1:0",
		"-kaiju", "127.0.0.1:0",
	)
	stdin, err := cmd.StdinPipe()
	if err != nil {
		t.Fatal(err)
	}
	stdoutPipe, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	stderr := &syncBuffer{}
	cmd.Stderr = stderr
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}

	p := &startedProcess{
		cmd:    cmd,
		stdin:  stdin,
		stdout: bufio.NewReader(stdoutPipe),
		stderr: stderr,
	}
	t.Cleanup(func() {
		_ = p.stdin.Close()
		if !p.waited && p.cmd.Process != nil {
			_ = p.cmd.Process.Kill()
			_, _ = io.Copy(io.Discard, p.stdout)
			_ = p.cmd.Wait()
		}
	})

	lineCh := make(chan string, 1)
	errCh := make(chan error, 1)
	go func() {
		line, err := p.stdout.ReadString('\n')
		if err != nil {
			errCh <- err
			return
		}
		lineCh <- line
	}()

	select {
	case line := <-lineCh:
		if line != "ready\n" {
			t.Fatalf("first stdout line = %q, want %q (stderr=%s)", line, "ready\n", stderr.String())
		}
	case err := <-errCh:
		t.Fatalf("failed reading ready line: %v (stderr=%s)", err, stderr.String())
	case <-time.After(5 * time.Second):
		t.Fatalf("timed out waiting for ready line (stderr=%s)", stderr.String())
	}

	return p
}

func waitCleanExitWithin3s(t *testing.T, p *startedProcess) {
	t.Helper()
	start := time.Now()

	type exitResult struct {
		extraOut []byte
		err      error
	}
	doneCh := make(chan exitResult, 1)
	go func() {
		// Drain stdout pipe completely before Wait as required by os/exec.
		rest, _ := io.ReadAll(p.stdout)
		err := p.cmd.Wait()
		doneCh <- exitResult{extraOut: rest, err: err}
	}()

	select {
	case res := <-doneCh:
		p.waited = true
		if res.err != nil {
			t.Fatalf("expected exit 0, got %v (stderr=%s)", res.err, p.stderr.String())
		}
		if elapsed := time.Since(start); elapsed > 3*time.Second {
			t.Fatalf("shutdown took %v, want <= 3s", elapsed)
		}
		if len(res.extraOut) != 0 {
			t.Fatalf("unexpected extra stdout after ready: %q", string(res.extraOut))
		}
	case <-time.After(3 * time.Second):
		t.Fatalf("process did not exit within 3s (stderr=%s)", p.stderr.String())
	}
}

func assertSocketMode0600(t *testing.T, sockPath string) {
	t.Helper()
	fi, err := os.Lstat(sockPath)
	if err != nil {
		t.Fatalf("stat socket: %v", err)
	}
	if fi.Mode()&os.ModeSocket == 0 {
		t.Fatalf("expected socket mode, got %v", fi.Mode())
	}
	if fi.Mode().Perm() != 0o600 {
		t.Fatalf("socket perm = %04o, want 0600", fi.Mode().Perm())
	}
}

func assertSocketRemoved(t *testing.T, sockPath string) {
	t.Helper()
	if _, err := os.Lstat(sockPath); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("socket still exists or unexpected stat error: %v", err)
	}
}

func TestProcessReadySocketModeAndStdinClose(t *testing.T) {
	sockPath := filepath.Join(t.TempDir(), "ctrl.sock")
	proc := startDistributor(t, sockPath)

	assertSocketMode0600(t, sockPath)

	client := unixHTTPClient(sockPath)
	defer client.CloseIdleConnections()
	resp, err := client.Get("http://unix/v1/health")
	if err != nil {
		t.Fatalf("GET /v1/health over unix socket failed: %v", err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("health status = %d, want 200", resp.StatusCode)
	}
	var h api.Health
	if err := json.NewDecoder(resp.Body).Decode(&h); err != nil {
		t.Fatal(err)
	}
	if h.Configured {
		t.Fatalf("expected configured=false before PUT /v1/config")
	}

	// Closing stdin simulates Kaiju exiting.
	if err := proc.stdin.Close(); err != nil {
		t.Fatal(err)
	}
	waitCleanExitWithin3s(t, proc)
	assertSocketRemoved(t, sockPath)

	if !strings.Contains(proc.stderr.String(), "level=INFO") {
		t.Fatalf("expected slog text lines on stderr, got: %q", proc.stderr.String())
	}
}

func TestProcessSIGTERMAndStaleSocketReplacement(t *testing.T) {
	sockPath := filepath.Join(t.TempDir(), "ctrl.sock")

	// Leave a stale unix socket with loose permissions on disk first.
	stale, err := net.Listen("unix", sockPath)
	if err != nil {
		t.Fatal(err)
	}
	stale.(*net.UnixListener).SetUnlinkOnClose(false)
	if err := os.Chmod(sockPath, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := stale.Close(); err != nil {
		t.Fatal(err)
	}

	proc := startDistributor(t, sockPath)
	assertSocketMode0600(t, sockPath)

	// Hold an open streaming GET /v1/notices request while sending SIGTERM to prove shutdown still completes cleanly.
	client := unixHTTPClient(sockPath)
	defer client.CloseIdleConnections()
	noticesResp, err := client.Get("http://unix/v1/notices")
	if err != nil {
		t.Fatalf("GET /v1/notices failed: %v", err)
	}
	defer noticesResp.Body.Close()
	if noticesResp.StatusCode != http.StatusOK {
		t.Fatalf("notices status = %d, want 200", noticesResp.StatusCode)
	}

	if err := proc.cmd.Process.Signal(syscall.SIGTERM); err != nil {
		t.Fatal(err)
	}
	waitCleanExitWithin3s(t, proc)
	assertSocketRemoved(t, sockPath)
}

func TestProcessMissingSocketFlagExitsNonZero(t *testing.T) {
	cmd := exec.Command(binPath, "-altmount", "127.0.0.1:0", "-kaiju", "127.0.0.1:0")
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	err := cmd.Run()
	if err == nil {
		t.Fatal("expected non-zero exit when -socket is missing")
	}
	if stdout.Len() != 0 {
		t.Fatalf("expected empty stdout on startup error, got %q", stdout.String())
	}
	if stderr.Len() == 0 {
		t.Fatal("expected error log on stderr")
	}
}
