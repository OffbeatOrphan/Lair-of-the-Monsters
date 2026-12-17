//go:build exam

package exam

import (
	"bytes"
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"mime/multipart"
	"net/http"
	"net/textproto"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"
)

// AltMount runs the pinned AltMount container on a Docker --internal network with no route out.
type AltMount struct {
	Image         string
	NetworkName   string
	ContainerName string
	HostGateway   string
	ContainerIP   string
	BaseURL       string

	configDir   string
	username    string
	password    string
	jwt         string
	apiKey      string
	downloadKey string
	providerID  string
	http        *http.Client
}

// SubmitResult is AltMount's response to POST /api/nzb/streams.
type SubmitResult struct {
	StatusCode  int
	QueueID     string
	QueueStatus string
	Cached      bool
	VideoPath   string
	RawBody     string
	Elapsed     time.Duration
}

// StreamResult is one ranged HTTP read from AltMount's /api/files/stream endpoint.
type StreamResult struct {
	StatusCode int
	Data       []byte
	TTFB       time.Duration
	Elapsed    time.Duration
}

func randHex(n int) string {
	b := make([]byte, n)
	_, _ = rand.Read(b)
	return hex.EncodeToString(b)
}

func runDocker(ctx context.Context, args ...string) (string, string, error) {
	cmd := exec.CommandContext(ctx, "docker", args...)
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	err := cmd.Run()
	return strings.TrimSpace(stdout.String()), strings.TrimSpace(stderr.String()), err
}

// StartAltMount creates an isolated --internal Docker network, starts pinned AltMount, and bootstraps auth.
func StartAltMount(ctx context.Context, image string) (*AltMount, error) {
	suffix := randHex(4)
	cfgDir, err := os.MkdirTemp("", "kaiju-exam-am-*")
	if err != nil {
		return nil, err
	}
	if err := os.Chmod(cfgDir, 0o777); err != nil {
		_ = os.RemoveAll(cfgDir)
		return nil, err
	}

	am := &AltMount{
		Image:         image,
		NetworkName:   "kaiju-exam-" + suffix + "-net",
		ContainerName: "kaiju-exam-" + suffix + "-am",
		configDir:     cfgDir,
		username:      "exam",
		password:      "exampassword123",
		http:          &http.Client{},
	}

	cleanupOnErr := func(err error) (*AltMount, error) {
		am.Stop()
		return nil, err
	}

	// Create an --internal network so AltMount has zero internet egress.
	if _, stderr, err := runDocker(ctx, "network", "create", "--internal", am.NetworkName); err != nil {
		return cleanupOnErr(fmt.Errorf("docker network create: %w: %s", err, stderr))
	}
	gw, stderr, err := runDocker(ctx, "network", "inspect", am.NetworkName, "--format", "{{(index .IPAM.Config 0).Gateway}}")
	if err != nil || gw == "" {
		return cleanupOnErr(fmt.Errorf("inspect network gateway: %w: %s", err, stderr))
	}
	am.HostGateway = gw

	internalFlag, _, err := runDocker(ctx, "network", "inspect", am.NetworkName, "--format", "{{.Internal}}")
	if err != nil || internalFlag != "true" {
		return cleanupOnErr(fmt.Errorf("expected internal Docker network, got %q (%v)", internalFlag, err))
	}

	secretBytes := make([]byte, 48)
	_, _ = rand.Read(secretBytes)
	jwtSecret := base64.RawURLEncoding.EncodeToString(secretBytes)

	if _, stderr, err := runDocker(ctx,
		"run", "-d",
		"--name", am.ContainerName,
		"--network", am.NetworkName,
		"-e", "JWT_SECRET="+jwtSecret,
		"-e", "COOKIE_DOMAIN=localhost",
		"-e", fmt.Sprintf("PUID=%d", os.Getuid()),
		"-e", fmt.Sprintf("PGID=%d", os.Getgid()),
		"-e", "PORT=8080",
		"-v", am.configDir+":/config",
		am.Image,
	); err != nil {
		return cleanupOnErr(fmt.Errorf("docker run altmount: %w: %s", err, stderr))
	}

	ip, stderr, err := runDocker(ctx, "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", am.ContainerName)
	if err != nil || ip == "" {
		return cleanupOnErr(fmt.Errorf("inspect altmount IP: %w: %s", err, stderr))
	}
	am.ContainerIP = ip
	am.BaseURL = "http://" + ip + ":8080"

	if err := am.waitLive(ctx); err != nil {
		logs, logErr, _ := runDocker(context.Background(), "logs", "--tail", "80", am.ContainerName)
		return cleanupOnErr(fmt.Errorf("altmount did not become live: %w\nstdout: %s\nstderr: %s", err, logs, logErr))
	}

	if err := am.verifyNoDefaultRoute(ctx); err != nil {
		return cleanupOnErr(err)
	}

	if err := am.bootstrap(ctx); err != nil {
		return cleanupOnErr(err)
	}
	return am, nil
}

func (am *AltMount) waitLive(ctx context.Context) error {
	deadlineCtx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	tick := time.NewTicker(100 * time.Millisecond)
	defer tick.Stop()
	var lastErr error
	for {
		reqCtx, reqCancel := context.WithTimeout(deadlineCtx, 2*time.Second)
		st, _, _, err := am.doJSON(reqCtx, http.MethodGet, "/live", nil, false)
		reqCancel()
		if err == nil && st == http.StatusOK {
			return nil
		}
		if err != nil {
			lastErr = err
		} else {
			lastErr = fmt.Errorf("HTTP %d", st)
		}
		select {
		case <-deadlineCtx.Done():
			return fmt.Errorf("%w (last: %v)", deadlineCtx.Err(), lastErr)
		case <-tick.C:
		}
	}
}

func (am *AltMount) verifyNoDefaultRoute(ctx context.Context) error {
	out, stderr, err := runDocker(ctx, "exec", am.ContainerName, "cat", "/proc/net/route")
	if err != nil {
		return fmt.Errorf("check container routes: %w: %s", err, stderr)
	}
	lines := strings.Split(out, "\n")
	for _, ln := range lines[1:] {
		fields := strings.Fields(ln)
		if len(fields) >= 2 && fields[1] == "00000000" {
			return fmt.Errorf("altmount container unexpectedly has a default route: %s", ln)
		}
	}
	return nil
}

var jwtCookieRE = regexp.MustCompile(`(?:^|[;,]\s*)JWT=([^;]+)`)

func (am *AltMount) bootstrap(ctx context.Context) error {
	st, body, _, err := am.doJSON(ctx, http.MethodPost, "/api/auth/register", map[string]string{
		"username": am.username,
		"password": am.password,
	}, false)
	if err != nil || (st != http.StatusOK && st != http.StatusCreated) {
		return fmt.Errorf("altmount register (%d, %v): %s", st, err, string(body))
	}
	var reg struct {
		Data struct {
			User struct {
				APIKey string `json:"api_key"`
			} `json:"user"`
		} `json:"data"`
	}
	if err := json.Unmarshal(body, &reg); err != nil || reg.Data.User.APIKey == "" {
		return fmt.Errorf("parse register response: %v (%s)", err, string(body))
	}
	am.apiKey = reg.Data.User.APIKey
	sum := sha256.Sum256([]byte(am.apiKey))
	am.downloadKey = hex.EncodeToString(sum[:])

	st, body, hdr, err := am.doJSON(ctx, http.MethodPost, "/api/auth/login", map[string]string{
		"username": am.username,
		"password": am.password,
	}, false)
	if err != nil || st != http.StatusOK {
		return fmt.Errorf("altmount login (%d, %v): %s", st, err, string(body))
	}
	for _, c := range hdr.Values("Set-Cookie") {
		if m := jwtCookieRE.FindStringSubmatch(c); len(m) == 2 {
			am.jwt = m[1]
			break
		}
	}
	if am.jwt == "" {
		return fmt.Errorf("altmount login returned no JWT cookie")
	}

	if err := am.patchSection(ctx, "stremio", map[string]any{"stremio": map[string]any{"enabled": true}}); err != nil {
		return err
	}
	return am.patchSection(ctx, "log", map[string]any{"log": map[string]any{"level": "debug"}})
}

func (am *AltMount) doJSON(ctx context.Context, method, path string, payload any, withJWT bool) (int, []byte, http.Header, error) {
	var bodyReader io.Reader
	if payload != nil {
		raw, err := json.Marshal(payload)
		if err != nil {
			return 0, nil, nil, err
		}
		bodyReader = bytes.NewReader(raw)
	}
	req, err := http.NewRequestWithContext(ctx, method, am.BaseURL+path, bodyReader)
	if err != nil {
		return 0, nil, nil, err
	}
	if payload != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	if withJWT && am.jwt != "" {
		req.Header.Set("Cookie", "JWT="+am.jwt)
	}
	resp, err := am.http.Do(req)
	if err != nil {
		return 0, nil, nil, err
	}
	data, readErr := io.ReadAll(resp.Body)
	_ = resp.Body.Close()
	return resp.StatusCode, data, resp.Header, readErr
}

func (am *AltMount) patchSection(ctx context.Context, section string, payload map[string]any) error {
	st, body, _, err := am.doJSON(ctx, http.MethodPatch, "/api/config/"+section, payload, true)
	if err != nil {
		return fmt.Errorf("PATCH /api/config/%s: %w", section, err)
	}
	if st < 200 || st >= 300 {
		return fmt.Errorf("PATCH /api/config/%s: status %d: %s", section, st, string(body))
	}
	var env struct {
		Success *bool `json:"success"`
	}
	if json.Unmarshal(body, &env) == nil && env.Success != nil && !*env.Success {
		return fmt.Errorf("PATCH /api/config/%s rejected: %s", section, string(body))
	}
	return nil
}

// Configure sets AltMount's settings and points its only NNTP provider at the Distributor's door.
func (am *AltMount) Configure(ctx context.Context, providerHost string, providerPort int, user, pass string, maxConns int) error {
	if maxConns < 2 {
		maxConns = 2
	}
	sections := map[string]map[string]any{
		"import": {
			"max_processor_workers":             4,
			"queue_processing_interval_seconds": 1,
			"stream_headroom_connections":       0,
			"max_download_prefetch":             10,
			"failed_item_retention_hours":       1,
			"segment_sample_percentage":         1,
		},
		"streaming": {
			"max_prefetch":         60,
			"read_timeout_seconds": 120,
		},
		"segment_cache": {
			"enabled":      false,
			"memory_mb":    256,
			"max_size_gb":  10,
			"expiry_hours": 24,
		},
		"health": {
			"enabled":                                false,
			"acceptable_missing_segments_percentage": 0.0,
		},
		"par2_repair": {
			"enabled": false,
		},
		"stremio": {
			"enabled":       true,
			"nzb_ttl_hours": 1,
		},
		"sabnzbd": {
			"delete_guard_max_folders": 50,
		},
		"log": {
			"level": "debug",
		},
	}
	for name, body := range sections {
		if err := am.patchSection(ctx, name, map[string]any{name: body}); err != nil {
			return err
		}
	}
	if err := am.patchSection(ctx, "system", map[string]any{"memory_limit_mb": 0}); err != nil {
		return err
	}

	prov := map[string]any{
		"host":                     providerHost,
		"port":                     providerPort,
		"username":                 user,
		"password":                 pass,
		"max_connections":          maxConns,
		"min_connections_alive":    2, // 0 secretly means 2 in AltMount v0.4.0
		"inflight_requests":        10,
		"stat_inflight_requests":   100,
		"stream_inflight_requests": 10,
		"tls":                      false,
		"insecure_tls":             false,
		"enabled":                  true,
		"is_backup_provider":       false,
		"quota_bytes":              0,
		"max_article_age_days":     0,
	}

	if am.providerID == "" {
		st, body, _, err := am.doJSON(ctx, http.MethodPost, "/api/providers", prov, true)
		if err != nil || (st != http.StatusOK && st != http.StatusCreated) {
			return fmt.Errorf("POST /api/providers (%d, %v): %s", st, err, string(body))
		}
		var resp struct {
			Data struct {
				ID string `json:"id"`
			} `json:"data"`
		}
		if err := json.Unmarshal(body, &resp); err != nil || resp.Data.ID == "" {
			return fmt.Errorf("parse provider id: %v (%s)", err, string(body))
		}
		am.providerID = resp.Data.ID
	}
	prov["id"] = am.providerID
	// POST /api/providers ignores stream_inflight_requests in v0.4.0; PATCH /api/config/providers persists it.
	if err := am.patchSection(ctx, "providers", map[string]any{"providers": []any{prov}}); err != nil {
		return err
	}

	// Read back to verify the provider and key settings took effect.
	st, body, _, err := am.doJSON(ctx, http.MethodGet, "/api/config", nil, true)
	if err != nil || st != http.StatusOK {
		return fmt.Errorf("read-back GET /api/config (%d, %v): %s", st, err, string(body))
	}
	var cfgResp struct {
		Data struct {
			Providers []struct {
				Host           string `json:"host"`
				Port           int    `json:"port"`
				MaxConnections int    `json:"max_connections"`
			} `json:"providers"`
			Stremio struct {
				Enabled bool `json:"enabled"`
			} `json:"stremio"`
		} `json:"data"`
	}
	if err := json.Unmarshal(body, &cfgResp); err != nil {
		return fmt.Errorf("decode read-back config: %w", err)
	}
	if len(cfgResp.Data.Providers) != 1 || cfgResp.Data.Providers[0].Port != providerPort {
		return fmt.Errorf("altmount provider read-back mismatch: %+v", cfgResp.Data.Providers)
	}
	if !cfgResp.Data.Stremio.Enabled {
		return fmt.Errorf("altmount stremio did not remain enabled")
	}
	return nil
}

// SubmitNZB uploads an NZB via POST /api/nzb/streams and returns the resolved video path.
func (am *AltMount) SubmitNZB(ctx context.Context, nzb []byte, uploadName string, timeoutSec, season, episode int) (SubmitResult, error) {
	if !strings.HasSuffix(uploadName, ".nzb") {
		uploadName += ".nzb"
	}
	var body bytes.Buffer
	mw := multipart.NewWriter(&body)
	_ = mw.WriteField("category", "codename-kaiju")
	_ = mw.WriteField("timeout", strconv.Itoa(timeoutSec))
	if season > 0 {
		_ = mw.WriteField("season", strconv.Itoa(season))
	}
	if episode > 0 {
		_ = mw.WriteField("episode", strconv.Itoa(episode))
	}
	h := make(textproto.MIMEHeader)
	h.Set("Content-Disposition", fmt.Sprintf(`form-data; name="file"; filename="%s"`, uploadName))
	h.Set("Content-Type", "application/x-nzb")
	fw, err := mw.CreatePart(h)
	if err != nil {
		return SubmitResult{}, err
	}
	if _, err := fw.Write(nzb); err != nil {
		return SubmitResult{}, err
	}
	if err := mw.Close(); err != nil {
		return SubmitResult{}, err
	}

	reqCtx, cancel := context.WithTimeout(ctx, time.Duration(timeoutSec+15)*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(reqCtx, http.MethodPost, am.BaseURL+"/api/nzb/streams", &body)
	if err != nil {
		return SubmitResult{}, err
	}
	req.Header.Set("Content-Type", mw.FormDataContentType())
	req.Header.Set("X-Api-Key", am.apiKey)

	start := time.Now()
	resp, err := am.http.Do(req)
	if err != nil {
		return SubmitResult{Elapsed: time.Since(start)}, err
	}
	raw, readErr := io.ReadAll(resp.Body)
	_ = resp.Body.Close()
	elapsed := time.Since(start)
	if readErr != nil {
		return SubmitResult{StatusCode: resp.StatusCode, Elapsed: elapsed}, readErr
	}

	res := SubmitResult{
		StatusCode: resp.StatusCode,
		RawBody:    string(raw),
		Elapsed:    elapsed,
	}
	var parsed struct {
		QueueID     any    `json:"_queue_item_id"`
		QueueStatus string `json:"_queue_status"`
		Cached      bool   `json:"_cached"`
		Streams     []struct {
			URL string `json:"url"`
		} `json:"streams"`
	}
	if json.Unmarshal(raw, &parsed) == nil {
		if parsed.QueueID != nil {
			res.QueueID = fmt.Sprintf("%v", parsed.QueueID)
		}
		res.QueueStatus = parsed.QueueStatus
		res.Cached = parsed.Cached
		for _, s := range parsed.Streams {
			if u, err := url.Parse(s.URL); err == nil {
				if p := u.Query().Get("path"); p != "" {
					res.VideoPath = p
					break
				}
			}
		}
	}
	return res, nil
}

// StreamRange reads bytes [start, end] inclusive from AltMount's /api/files/stream endpoint.
func (am *AltMount) StreamRange(ctx context.Context, mediaPath string, start, end int64) (StreamResult, error) {
	q := url.Values{}
	q.Set("path", mediaPath)
	q.Set("download_key", am.downloadKey)
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, am.BaseURL+"/api/files/stream?"+q.Encode(), nil)
	if err != nil {
		return StreamResult{}, err
	}
	req.Header.Set("Range", fmt.Sprintf("bytes=%d-%d", start, end))

	t0 := time.Now()
	resp, err := am.http.Do(req)
	if err != nil {
		return StreamResult{}, err
	}
	defer resp.Body.Close()

	var buf bytes.Buffer
	tmp := make([]byte, 64*1024)
	var ttfb time.Duration
	gotFirst := false
	for {
		n, rerr := resp.Body.Read(tmp)
		if n > 0 {
			if !gotFirst {
				ttfb = time.Since(t0)
				gotFirst = true
			}
			buf.Write(tmp[:n])
		}
		if rerr == io.EOF {
			break
		}
		if rerr != nil {
			return StreamResult{StatusCode: resp.StatusCode, Data: buf.Bytes(), TTFB: ttfb, Elapsed: time.Since(t0)}, rerr
		}
	}
	elapsed := time.Since(t0)
	if !gotFirst {
		ttfb = elapsed
	}
	return StreamResult{
		StatusCode: resp.StatusCode,
		Data:       buf.Bytes(),
		TTFB:       ttfb,
		Elapsed:    elapsed,
	}, nil
}

// QueueItem is a minimal view of an AltMount queue entry.
type QueueItem struct {
	ID          any    `json:"id"`
	Status      string `json:"status"`
	StoragePath string `json:"storage_path"`
}

// ListQueue returns AltMount's current queue items.
func (am *AltMount) ListQueue(ctx context.Context) ([]QueueItem, error) {
	st, body, _, err := am.doJSON(ctx, http.MethodGet, "/api/queue?limit=100", nil, true)
	if err != nil || st != http.StatusOK {
		return nil, fmt.Errorf("GET /api/queue (%d, %v): %s", st, err, string(body))
	}
	var direct struct {
		Data []QueueItem `json:"data"`
	}
	if json.Unmarshal(body, &direct) == nil && direct.Data != nil {
		return direct.Data, nil
	}
	var wrapped struct {
		Data struct {
			Items []QueueItem `json:"items"`
			Queue []QueueItem `json:"queue"`
		} `json:"data"`
	}
	if err := json.Unmarshal(body, &wrapped); err != nil {
		return nil, err
	}
	if len(wrapped.Data.Items) > 0 {
		return wrapped.Data.Items, nil
	}
	return wrapped.Data.Queue, nil
}

// CleanupQueue cancels (if needed) and removes a queue item and its WebDAV files.
func (am *AltMount) CleanupQueue(ctx context.Context, queueID string) {
	if queueID == "" {
		return
	}
	st, body, _, err := am.doJSON(ctx, http.MethodGet, "/api/queue/"+queueID, nil, true)
	var storagePath string
	if err == nil && st == http.StatusOK {
		var item struct {
			Data QueueItem `json:"data"`
		}
		if json.Unmarshal(body, &item) == nil {
			storagePath = item.Data.StoragePath
			if item.Data.Status == "processing" {
				_, _, _, _ = am.doJSON(ctx, http.MethodPost, "/api/queue/"+queueID+"/cancel", nil, true)
			}
		}
	}
	_, _, _, _ = am.doJSON(ctx, http.MethodDelete, "/api/queue/"+queueID, nil, true)
	if storagePath != "" {
		clean := strings.TrimPrefix(storagePath, "/")
		segs := strings.Split(clean, "/")
		for i, s := range segs {
			segs[i] = url.PathEscape(s)
		}
		_, _, _, _ = am.doJSON(ctx, http.MethodDelete, "/webdav/"+strings.Join(segs, "/"), nil, true)
	}
}

// Logs reads AltMount's structured log file and container stderr/stdout.
func (am *AltMount) Logs(ctx context.Context) ([]string, error) {
	var lines []string
	logPath := filepath.Join(am.configDir, "altmount.log")
	if raw, err := os.ReadFile(logPath); err == nil {
		for _, ln := range strings.Split(string(raw), "\n") {
			if s := strings.TrimSpace(ln); s != "" {
				lines = append(lines, s)
			}
		}
	} else {
		out, _, err := runDocker(ctx, "exec", am.ContainerName, "cat", "/config/altmount.log")
		if err == nil {
			for _, ln := range strings.Split(out, "\n") {
				if s := strings.TrimSpace(ln); s != "" {
					lines = append(lines, s)
				}
			}
		}
	}
	stdout, stderr, _ := runDocker(ctx, "logs", am.ContainerName)
	for _, block := range []string{stdout, stderr} {
		for _, ln := range strings.Split(block, "\n") {
			if s := strings.TrimSpace(ln); s != "" {
				lines = append(lines, s)
			}
		}
	}
	return lines, nil
}

// AssertNeverDroppedServer inspects AltMount's logs for any 502 or provider drop/disable/cooldown event.
func (am *AltMount) AssertNeverDroppedServer(ctx context.Context) error {
	lines, err := am.Logs(ctx)
	if err != nil {
		return err
	}
	dropSignals := []string{
		"502 ",
		"status 502",
		"code=502",
		"code 502",
		"too many connections",
		"provider disabled",
		"disabling provider",
		"provider unavailable",
		"provider dropped",
		"marking provider",
		"provider cooldown",
		"cooldown",
		"backing off",
		"blacklisted",
		"no providers available",
		"all providers failed",
	}

	var hits []string
	for _, ln := range lines {
		text := ln
		if idx := strings.IndexByte(ln, '{'); idx >= 0 {
			var ev map[string]any
			if json.Unmarshal([]byte(ln[idx:]), &ev) == nil {
				// Inspect msg and error fields of JSON slog entries to avoid matching IDs or timestamps.
				var parts []string
				for _, k := range []string{"msg", "error", "err", "reason"} {
					if v, ok := ev[k]; ok {
						parts = append(parts, fmt.Sprintf("%v", v))
					}
				}
				text = strings.Join(parts, " ")
			}
		}
		lower := strings.ToLower(text)
		for _, sig := range dropSignals {
			if strings.Contains(lower, sig) {
				hits = append(hits, fmt.Sprintf("matched %q in %s", sig, ln))
				break
			}
		}
	}
	if len(hits) > 0 {
		limit := min(len(hits), 10)
		return fmt.Errorf("altmount log indicates server drop or 502 (%d matches):\n%s",
			len(hits), strings.Join(hits[:limit], "\n"))
	}
	return nil
}

// Stop tears down the container, network, and temporary config directory.
func (am *AltMount) Stop() {
	bg := context.Background()
	_, _, _ = runDocker(bg, "rm", "-f", am.ContainerName)
	_, _, _ = runDocker(bg, "network", "rm", am.NetworkName)
	if am.configDir != "" {
		_ = os.RemoveAll(am.configDir)
		am.configDir = ""
	}
}
