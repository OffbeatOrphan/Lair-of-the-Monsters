//go:build exam

package exam

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"time"

	"kaiju/distributor/internal/api"
)

// DistributorProc runs cmd/kaiju-distributor and talks to its control API over a Unix socket.
type DistributorProc struct {
	SocketPath   string
	AltMountHost string
	AltMountPort int
	KaijuAddr    string

	cmd    *exec.Cmd
	output *lockedBuffer
	done   chan error
	client *http.Client
}

// StartDistributor launches kaiju-distributor with its altmount door bound to altmountHost (the Docker bridge gateway).
func StartDistributor(ctx context.Context, bin, socketPath, altmountHost string) (*DistributorProc, error) {
	altAddr, altPort, err := freeTCPAddr(altmountHost)
	if err != nil {
		return nil, fmt.Errorf("pick altmount door port on %s: %w", altmountHost, err)
	}
	kaijuAddr, _, err := freeTCPAddr("127.0.0.1")
	if err != nil {
		return nil, fmt.Errorf("pick kaiju door port: %w", err)
	}

	out := &lockedBuffer{}
	cmd := exec.Command(bin,
		"-socket", socketPath,
		"-altmount", altAddr,
		"-kaiju", kaijuAddr,
	)
	cmd.Stdout = out
	cmd.Stderr = out
	if err := cmd.Start(); err != nil {
		return nil, fmt.Errorf("start kaiju-distributor: %w", err)
	}

	transport := &http.Transport{
		DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
			var d net.Dialer
			return d.DialContext(ctx, "unix", socketPath)
		},
	}

	d := &DistributorProc{
		SocketPath:   socketPath,
		AltMountHost: altmountHost,
		AltMountPort: altPort,
		KaijuAddr:    kaijuAddr,
		cmd:          cmd,
		output:       out,
		done:         make(chan error, 1),
		client:       &http.Client{Transport: transport},
	}
	go func() { d.done <- cmd.Wait() }()

	if err := d.waitReady(ctx); err != nil {
		d.Stop()
		return nil, fmt.Errorf("kaiju-distributor not ready: %w", err)
	}
	return d, nil
}

func (d *DistributorProc) waitReady(ctx context.Context) error {
	tick := time.NewTicker(25 * time.Millisecond)
	defer tick.Stop()
	for {
		checkCtx, cancel := context.WithTimeout(ctx, 500*time.Millisecond)
		_, err := d.Health(checkCtx)
		cancel()
		if err == nil {
			return nil
		}
		select {
		case err := <-d.done:
			return fmt.Errorf("exited early (%v): %s", err, d.output.String())
		case <-ctx.Done():
			return fmt.Errorf("%w (last health: %v; output: %s)", ctx.Err(), err, d.output.String())
		case <-tick.C:
		}
	}
}

// Configure sends PUT /v1/config with the full provider, plan, settings, and backend logins.
func (d *DistributorProc) Configure(ctx context.Context, cfg api.Config) error {
	raw, err := json.Marshal(cfg)
	if err != nil {
		return err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPut, "http://distributor/v1/config", bytes.NewReader(raw))
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := d.client.Do(req)
	if err != nil {
		return err
	}
	body, _ := io.ReadAll(resp.Body)
	_ = resp.Body.Close()
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return fmt.Errorf("PUT /v1/config: status %d: %s", resp.StatusCode, string(body))
	}
	return nil
}

// Health calls GET /v1/health.
func (d *DistributorProc) Health(ctx context.Context) (api.Health, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, "http://distributor/v1/health", nil)
	if err != nil {
		return api.Health{}, err
	}
	resp, err := d.client.Do(req)
	if err != nil {
		return api.Health{}, err
	}
	body, err := io.ReadAll(resp.Body)
	_ = resp.Body.Close()
	if err != nil {
		return api.Health{}, err
	}
	if resp.StatusCode != http.StatusOK {
		return api.Health{}, fmt.Errorf("GET /v1/health: status %d: %s", resp.StatusCode, string(body))
	}
	var h api.Health
	if err := json.Unmarshal(body, &h); err != nil {
		return api.Health{}, fmt.Errorf("decode health: %w", err)
	}
	return h, nil
}

// CheckStream reads newline-delimited api.Event messages from POST /v1/copies.
type CheckStream struct {
	body    io.ReadCloser
	scanner *bufio.Scanner
}

// Next returns the next event, or io.EOF when the stream finishes.
func (s *CheckStream) Next() (api.Event, error) {
	for s.scanner.Scan() {
		line := bytes.TrimSpace(s.scanner.Bytes())
		if len(line) == 0 {
			continue
		}
		var ev api.Event
		if err := json.Unmarshal(line, &ev); err != nil {
			return api.Event{}, fmt.Errorf("decode event %q: %w", string(line), err)
		}
		return ev, nil
	}
	if err := s.scanner.Err(); err != nil {
		return api.Event{}, err
	}
	return api.Event{}, io.EOF
}

// Close closes the underlying HTTP response body.
func (s *CheckStream) Close() error {
	return s.body.Close()
}

// StartCheck opens POST /v1/copies and returns a live event stream.
func (d *DistributorProc) StartCheck(ctx context.Context, cc api.CopyCheck) (*CheckStream, error) {
	raw, err := json.Marshal(cc)
	if err != nil {
		return nil, err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, "http://distributor/v1/copies", bytes.NewReader(raw))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := d.client.Do(req)
	if err != nil {
		return nil, err
	}
	if resp.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(resp.Body)
		_ = resp.Body.Close()
		return nil, fmt.Errorf("POST /v1/copies: status %d: %s", resp.StatusCode, string(body))
	}
	sc := bufio.NewScanner(resp.Body)
	sc.Buffer(make([]byte, 0, 64*1024), 1024*1024)
	return &CheckStream{body: resp.Body, scanner: sc}, nil
}

// SetPlaying calls POST /v1/copies/{id}/playing.
func (d *DistributorProc) SetPlaying(ctx context.Context, copyID string, playing bool) error {
	raw, err := json.Marshal(api.Playing{Playing: playing})
	if err != nil {
		return err
	}
	endpoint := "http://distributor/v1/copies/" + url.PathEscape(copyID) + "/playing"
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, endpoint, bytes.NewReader(raw))
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := d.client.Do(req)
	if err != nil {
		return err
	}
	body, _ := io.ReadAll(resp.Body)
	_ = resp.Body.Close()
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return fmt.Errorf("POST /v1/copies/%s/playing: status %d: %s", copyID, resp.StatusCode, string(body))
	}
	return nil
}

// Refuse calls POST /v1/copies/{id}/refuse.
func (d *DistributorProc) Refuse(ctx context.Context, copyID string) error {
	endpoint := "http://distributor/v1/copies/" + url.PathEscape(copyID) + "/refuse"
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, endpoint, nil)
	if err != nil {
		return err
	}
	resp, err := d.client.Do(req)
	if err != nil {
		return err
	}
	body, _ := io.ReadAll(resp.Body)
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusNoContent && resp.StatusCode != http.StatusOK {
		return fmt.Errorf("POST /v1/copies/%s/refuse: status %d: %s", copyID, resp.StatusCode, string(body))
	}
	return nil
}

// Forget calls DELETE /v1/copies/{id}.
func (d *DistributorProc) Forget(ctx context.Context, copyID string) error {
	endpoint := "http://distributor/v1/copies/" + url.PathEscape(copyID)
	req, err := http.NewRequestWithContext(ctx, http.MethodDelete, endpoint, nil)
	if err != nil {
		return err
	}
	resp, err := d.client.Do(req)
	if err != nil {
		return err
	}
	body, _ := io.ReadAll(resp.Body)
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusNoContent && resp.StatusCode != http.StatusNotFound {
		return fmt.Errorf("DELETE /v1/copies/%s: status %d: %s", copyID, resp.StatusCode, string(body))
	}
	return nil
}

// Output returns combined stdout/stderr from kaiju-distributor.
func (d *DistributorProc) Output() string {
	return d.output.String()
}

// Stop terminates the kaiju-distributor process.
func (d *DistributorProc) Stop() {
	if d.cmd == nil || d.cmd.Process == nil {
		return
	}
	_ = d.cmd.Process.Signal(os.Interrupt)
	select {
	case <-d.done:
	case <-time.After(2 * time.Second):
		_ = d.cmd.Process.Kill()
		<-d.done
	}
}
