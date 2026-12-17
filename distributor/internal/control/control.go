// Package control serves the Distributor's HTTP control API over its unix socket.
package control

import (
	"bytes"
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net"
	"net/http"
	"sort"
	"strings"
	"sync"

	"kaiju/distributor/internal/api"
	"kaiju/distributor/internal/copies"
	"kaiju/distributor/internal/nntp"
	"kaiju/distributor/internal/settings"
)

const (
	// 32 MB accommodates season-pack piece lists while capping unbounded bodies.
	maxBodyBytes = 32 << 20
	// Per-subscriber notice buffer so bursts do not drop while slow readers cannot stall others.
	noticeBufSize = 64
)

// Deps are the parts the control socket drives.
type Deps struct {
	Pool interface {
		nntp.Upstream
		Configure(nntp.Provider, int, settings.Settings)
		LoginTest(context.Context, nntp.Provider) (int, error)
	}
	Server interface {
		Configure(settings.Settings, map[string]api.Login)
	}
	Gate interface {
		Configure(settings.Settings)
		Check(ctx context.Context, reg *copies.Registry, id string, emit func(api.Event))
		Ahead(ctx context.Context, reg *copies.Registry, id string, notice func(api.Notice))
	}
	Copies map[string]*copies.Registry
	Log    *slog.Logger
}

type copyKey struct {
	backend string
	id      string
}

type aheadRun struct {
	cancel context.CancelFunc
}

type handler struct {
	pool interface {
		nntp.Upstream
		Configure(nntp.Provider, int, settings.Settings)
		LoginTest(context.Context, nntp.Provider) (int, error)
	}
	server interface {
		Configure(settings.Settings, map[string]api.Login)
	}
	gate interface {
		Configure(settings.Settings)
		Check(ctx context.Context, reg *copies.Registry, id string, emit func(api.Event))
		Ahead(ctx context.Context, reg *copies.Registry, id string, notice func(api.Notice))
	}
	copies       map[string]*copies.Registry
	backendNames []string
	log          *slog.Logger
	mux          *http.ServeMux
	hub          *noticeHub

	baseCtx    context.Context
	baseCancel context.CancelFunc

	cfgMu sync.Mutex

	stateMu     sync.Mutex
	closed      bool
	configured  bool
	curSettings settings.Settings
	tracked     map[copyKey]struct{}
	ahead       map[copyKey]*aheadRun
	wg          sync.WaitGroup
}

// New returns the HTTP handler for the Distributor's control socket.
func New(d Deps) http.Handler {
	log := d.Log
	if log == nil {
		log = slog.New(slog.DiscardHandler)
	}
	regs := make(map[string]*copies.Registry, len(d.Copies))
	names := make([]string, 0, len(d.Copies))
	for name, reg := range d.Copies {
		if reg == nil {
			continue
		}
		regs[name] = reg
		names = append(names, name)
	}
	sort.Strings(names)

	baseCtx, baseCancel := context.WithCancel(context.Background())
	h := &handler{
		pool:         d.Pool,
		server:       d.Server,
		gate:         d.Gate,
		copies:       regs,
		backendNames: names,
		log:          log,
		mux:          http.NewServeMux(),
		hub:          newNoticeHub(),
		baseCtx:      baseCtx,
		baseCancel:   baseCancel,
		curSettings:  settings.Default(),
		tracked:      make(map[copyKey]struct{}),
		ahead:        make(map[copyKey]*aheadRun),
	}

	h.mux.HandleFunc("PUT /v1/config", h.handleConfig)
	h.mux.HandleFunc("GET /v1/health", h.handleHealth)
	h.mux.HandleFunc("POST /v1/login-test", h.handleLoginTest)
	h.mux.HandleFunc("POST /v1/copies", h.handleCopies)
	h.mux.HandleFunc("POST /v1/copies/{id}/refuse", h.handleRefuse)
	h.mux.HandleFunc("POST /v1/copies/{id}/playing", h.handlePlaying)
	h.mux.HandleFunc("DELETE /v1/copies/{id}", h.handleDelete)
	h.mux.HandleFunc("GET /v1/notices", h.handleNotices)

	return h
}

// Close cancels active check-ahead runs, notice streams, and checks, then waits for check-ahead goroutines to exit.
func (h *handler) Close() {
	h.stateMu.Lock()
	if h.closed {
		h.stateMu.Unlock()
		return
	}
	h.closed = true
	for k, run := range h.ahead {
		run.cancel()
		delete(h.ahead, k)
	}
	h.stateMu.Unlock()

	h.baseCancel()
	h.wg.Wait()
}

func (h *handler) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	matched, pattern := h.mux.Handler(r)
	if pattern != "" {
		h.mux.ServeHTTP(w, r)
		return
	}
	// Intercept mux-generated 404/405 so every error response uses api.Error JSON.
	rec := &statusSniffer{header: make(http.Header)}
	matched.ServeHTTP(rec, r)
	if allow := rec.header.Get("Allow"); allow != "" {
		w.Header().Set("Allow", allow)
	}
	if rec.status == http.StatusMethodNotAllowed {
		writeError(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	writeError(w, http.StatusNotFound, "not found")
}

type statusSniffer struct {
	header http.Header
	status int
}

func (s *statusSniffer) Header() http.Header         { return s.header }
func (s *statusSniffer) Write(b []byte) (int, error) { return len(b), nil }
func (s *statusSniffer) WriteHeader(code int)        { s.status = code }

func (h *handler) handleConfig(w http.ResponseWriter, r *http.Request) {
	cfg := api.Config{Settings: settings.Default()}
	if status, msg := decodeJSON(w, r, &cfg); status != 0 {
		writeError(w, status, msg)
		return
	}
	if err := validateConfig(cfg); err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}

	logins := make(map[string]api.Login, len(cfg.Backends))
	for k, v := range cfg.Backends {
		logins[k] = v
	}

	h.cfgMu.Lock()
	defer h.cfgMu.Unlock()

	h.pool.Configure(cfg.Provider, cfg.Plan, cfg.Settings)
	h.server.Configure(cfg.Settings, logins)
	h.gate.Configure(cfg.Settings)

	h.stateMu.Lock()
	h.configured = true
	h.curSettings = cfg.Settings
	h.stateMu.Unlock()

	h.log.Info("config applied", "plan", cfg.Plan, "backends", len(logins))
	w.WriteHeader(http.StatusNoContent)
}

func (h *handler) handleHealth(w http.ResponseWriter, r *http.Request) {
	h.stateMu.Lock()
	configured := h.configured
	copyCount := 0
	for k := range h.tracked {
		if reg := h.copies[k.backend]; reg != nil {
			if _, _, ok := reg.Get(k.id); ok {
				copyCount++
			}
		}
	}
	h.stateMu.Unlock()

	playing := false
	for _, name := range h.backendNames {
		if h.copies[name].Playing() {
			playing = true
			break
		}
	}

	writeJSON(w, http.StatusOK, api.Health{
		Configured: configured,
		Pool:       h.pool.Status(),
		Playing:    playing,
		Copies:     copyCount,
	})
}

func (h *handler) handleLoginTest(w http.ResponseWriter, r *http.Request) {
	var pr nntp.Provider
	if status, msg := decodeJSON(w, r, &pr); status != 0 {
		writeError(w, status, msg)
		return
	}
	if err := validateProvider(pr); err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}

	code, err := h.pool.LoginTest(r.Context(), pr)
	if err != nil {
		writeJSON(w, http.StatusOK, api.LoginTest{
			OK:      false,
			Code:    code,
			Message: sanitizeProviderError(err, pr),
		})
		return
	}
	writeJSON(w, http.StatusOK, api.LoginTest{
		OK:   true,
		Code: code,
	})
}

func (h *handler) handleCopies(w http.ResponseWriter, r *http.Request) {
	if r.ContentLength > maxBodyBytes {
		writeError(w, http.StatusRequestEntityTooLarge, "request body exceeds 32 MB limit")
		return
	}

	h.stateMu.Lock()
	configured := h.configured
	h.stateMu.Unlock()
	if !configured {
		writeError(w, http.StatusConflict, "distributor is not configured")
		return
	}

	var req api.CopyCheck
	if status, msg := decodeJSON(w, r, &req); status != 0 {
		writeError(w, status, msg)
		return
	}
	reg, episodes, err := h.validateCopyCheck(req)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}

	// Re-registering an existing ID stops any prior check-ahead for it.
	h.stopAhead(copyKey{backend: req.Backend, id: req.ID})
	reg.Register(copies.Copy{
		ID:          req.ID,
		Pieces:      req.Pieces,
		Extras:      req.Extras,
		FirstPieces: req.FirstPieces,
		Episodes:    episodes,
	})
	h.stateMu.Lock()
	h.tracked[copyKey{backend: req.Backend, id: req.ID}] = struct{}{}
	h.stateMu.Unlock()

	w.Header().Set("Content-Type", "application/x-ndjson")
	w.Header().Set("Cache-Control", "no-cache")
	w.WriteHeader(http.StatusOK)
	rc := http.NewResponseController(w)
	_ = rc.Flush()

	checkCtx, cancel := context.WithCancel(r.Context())
	defer cancel()
	stopBase := context.AfterFunc(h.baseCtx, cancel)
	defer stopBase()

	var writeMu sync.Mutex
	emit := func(ev api.Event) {
		line, err := json.Marshal(ev)
		if err != nil {
			return
		}
		line = append(line, '\n')
		writeMu.Lock()
		defer writeMu.Unlock()
		if checkCtx.Err() != nil {
			return
		}
		if _, err := w.Write(line); err != nil {
			cancel()
			return
		}
		if err := rc.Flush(); err != nil {
			cancel()
		}
	}

	h.gate.Check(checkCtx, reg, req.ID, emit)
}

func (h *handler) handleRefuse(w http.ResponseWriter, r *http.Request) {
	if r.ContentLength > maxBodyBytes {
		writeError(w, http.StatusRequestEntityTooLarge, "request body exceeds 32 MB limit")
		return
	}
	id := r.PathValue("id")
	matches := h.findCopy(id)
	if len(matches) == 0 {
		writeError(w, http.StatusNotFound, "copy not found")
		return
	}
	for _, m := range matches {
		m.reg.Set(id, func(s *copies.State) {
			s.Refused = true
			s.Playing = false
		})
		h.stopAhead(copyKey{backend: m.backend, id: id})
	}
	w.WriteHeader(http.StatusNoContent)
}

func (h *handler) handlePlaying(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Playing *bool `json:"playing"`
	}
	if status, msg := decodeJSON(w, r, &body); status != 0 {
		writeError(w, status, msg)
		return
	}
	if body.Playing == nil {
		writeError(w, http.StatusBadRequest, "playing field is required")
		return
	}

	id := r.PathValue("id")
	matches := h.findCopy(id)
	if len(matches) == 0 {
		writeError(w, http.StatusNotFound, "copy not found")
		return
	}

	playing := *body.Playing
	for _, m := range matches {
		key := copyKey{backend: m.backend, id: id}
		if playing {
			var refused bool
			m.reg.Set(id, func(s *copies.State) {
				if s.Refused {
					refused = true
					return
				}
				s.Playing = true
			})
			if !refused {
				h.startAheadOnce(key, m.reg)
			}
		} else {
			m.reg.Set(id, func(s *copies.State) {
				s.Playing = false
			})
			h.stopAhead(key)
		}
	}
	w.WriteHeader(http.StatusNoContent)
}

func (h *handler) handleDelete(w http.ResponseWriter, r *http.Request) {
	if r.ContentLength > maxBodyBytes {
		writeError(w, http.StatusRequestEntityTooLarge, "request body exceeds 32 MB limit")
		return
	}
	id := r.PathValue("id")
	matches := h.findCopy(id)
	if len(matches) == 0 {
		writeError(w, http.StatusNotFound, "copy not found")
		return
	}
	for _, m := range matches {
		key := copyKey{backend: m.backend, id: id}
		h.stopAhead(key)
		m.reg.Forget(id)
		h.stateMu.Lock()
		delete(h.tracked, key)
		h.stateMu.Unlock()
	}
	w.WriteHeader(http.StatusNoContent)
}

func (h *handler) handleNotices(w http.ResponseWriter, r *http.Request) {
	// Subscribe before flushing response headers so callers never miss notices sent after 200 OK.
	sub := h.hub.subscribe()
	defer h.hub.unsubscribe(sub)

	w.Header().Set("Content-Type", "application/x-ndjson")
	w.Header().Set("Cache-Control", "no-cache")
	w.WriteHeader(http.StatusOK)
	rc := http.NewResponseController(w)
	_ = rc.Flush()

	for {
		select {
		case <-r.Context().Done():
			return
		case <-h.baseCtx.Done():
			return
		case n := <-sub:
			if h.baseCtx.Err() != nil {
				return
			}
			line, err := json.Marshal(n)
			if err != nil {
				continue
			}
			line = append(line, '\n')
			if _, err := w.Write(line); err != nil {
				return
			}
			if err := rc.Flush(); err != nil {
				return
			}
		}
	}
}

type copyMatch struct {
	backend string
	reg     *copies.Registry
}

func (h *handler) findCopy(id string) []copyMatch {
	if id == "" {
		return nil
	}
	var out []copyMatch
	for _, name := range h.backendNames {
		reg := h.copies[name]
		if _, _, ok := reg.Get(id); ok {
			out = append(out, copyMatch{backend: name, reg: reg})
		}
	}
	return out
}

func (h *handler) startAheadOnce(key copyKey, reg *copies.Registry) {
	h.stateMu.Lock()
	if h.closed || !h.curSettings.CheckAhead {
		h.stateMu.Unlock()
		return
	}
	if _, exists := h.ahead[key]; exists {
		h.stateMu.Unlock()
		return
	}
	ctx, cancel := context.WithCancel(h.baseCtx)
	// Keep the entry until playing=false, refuse, or DELETE so repeated playing=true calls start Ahead only once.
	h.ahead[key] = &aheadRun{cancel: cancel}
	h.wg.Add(1)
	h.stateMu.Unlock()

	go func() {
		defer h.wg.Done()
		defer cancel()
		h.gate.Ahead(ctx, reg, key.id, h.hub.broadcast)
	}()
}

func (h *handler) stopAhead(key copyKey) {
	h.stateMu.Lock()
	run := h.ahead[key]
	delete(h.ahead, key)
	h.stateMu.Unlock()
	if run != nil {
		run.cancel()
	}
}

func validateConfig(cfg api.Config) error {
	if err := validateProvider(cfg.Provider); err != nil {
		return err
	}
	if cfg.Plan < 2 {
		return fmt.Errorf("plan_connections must be at least 2, got %d", cfg.Plan)
	}
	if err := cfg.Settings.Validate(); err != nil {
		return err
	}
	for name := range cfg.Backends {
		if strings.TrimSpace(name) == "" {
			return errors.New("backend name must not be empty")
		}
	}
	return nil
}

func validateProvider(pr nntp.Provider) error {
	if strings.TrimSpace(pr.Host) == "" {
		return errors.New("provider.host is required")
	}
	if pr.Port < 1 || pr.Port > 65535 {
		return fmt.Errorf("provider.port must be in 1..65535, got %d", pr.Port)
	}
	return nil
}

func (h *handler) validateCopyCheck(req api.CopyCheck) (*copies.Registry, int, error) {
	if strings.TrimSpace(req.ID) == "" {
		return nil, 0, errors.New("id is required")
	}
	if strings.TrimSpace(req.Backend) == "" {
		return nil, 0, errors.New("backend is required")
	}
	reg := h.copies[req.Backend]
	if reg == nil {
		return nil, 0, errors.New("unknown backend")
	}
	if len(req.Pieces) == 0 {
		return nil, 0, errors.New("pieces must not be empty")
	}
	for _, m := range req.Pieces {
		if m == "" {
			return nil, 0, errors.New("pieces must not contain an empty message-id")
		}
	}
	if req.Episodes < 0 {
		return nil, 0, fmt.Errorf("episodes must not be negative, got %d", req.Episodes)
	}
	episodes := req.Episodes
	if episodes == 0 {
		episodes = 1
	}
	return reg, episodes, nil
}

func decodeJSON(w http.ResponseWriter, r *http.Request, dst any) (int, string) {
	if r.ContentLength > maxBodyBytes {
		return http.StatusRequestEntityTooLarge, "request body exceeds 32 MB limit"
	}
	data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, maxBodyBytes))
	if err != nil {
		var maxErr *http.MaxBytesError
		if errors.As(err, &maxErr) {
			return http.StatusRequestEntityTooLarge, "request body exceeds 32 MB limit"
		}
		return http.StatusBadRequest, "failed to read request body"
	}
	dec := json.NewDecoder(bytes.NewReader(data))
	if err := dec.Decode(dst); err != nil {
		return classifyJSONError(err)
	}
	var extra any
	if err := dec.Decode(&extra); err != io.EOF {
		return http.StatusBadRequest, "request body must contain a single JSON value"
	}
	return 0, ""
}

func classifyJSONError(err error) (int, string) {
	var maxErr *http.MaxBytesError
	if errors.As(err, &maxErr) {
		return http.StatusRequestEntityTooLarge, "request body exceeds 32 MB limit"
	}
	if errors.Is(err, io.EOF) {
		return http.StatusBadRequest, "request body must not be empty"
	}
	if errors.Is(err, io.ErrUnexpectedEOF) {
		return http.StatusBadRequest, "malformed JSON: unexpected end of input"
	}
	var syntaxErr *json.SyntaxError
	if errors.As(err, &syntaxErr) {
		return http.StatusBadRequest, fmt.Sprintf("malformed JSON at byte %d", syntaxErr.Offset)
	}
	var typeErr *json.UnmarshalTypeError
	if errors.As(err, &typeErr) {
		if typeErr.Field != "" {
			return http.StatusBadRequest, fmt.Sprintf("invalid value for %s: expected %s", typeErr.Field, typeErr.Type)
		}
		return http.StatusBadRequest, fmt.Sprintf("invalid JSON value: expected %s", typeErr.Type)
	}
	return http.StatusBadRequest, err.Error()
}

// sanitizeProviderError strips hostnames, IP addresses, and credentials from errors returned to callers.
func sanitizeProviderError(err error, pr nntp.Provider) string {
	if errors.Is(err, context.Canceled) {
		return "cancelled"
	}
	if errors.Is(err, context.DeadlineExceeded) {
		return "timed out"
	}
	var dnsErr *net.DNSError
	if errors.As(err, &dnsErr) {
		return "host lookup failed"
	}
	var addrErr *net.AddrError
	if errors.As(err, &addrErr) {
		return "invalid address"
	}
	var certErr *tls.CertificateVerificationError
	var hostErr x509.HostnameError
	var authErr x509.UnknownAuthorityError
	if errors.As(err, &certErr) || errors.As(err, &hostErr) || errors.As(err, &authErr) {
		return "TLS verification failed"
	}
	var opErr *net.OpError
	if errors.As(err, &opErr) && opErr.Err != nil {
		msg := fmt.Sprintf("%s failed: %s", opErr.Op, opErr.Err.Error())
		return scrubSecrets(msg, pr)
	}
	return scrubSecrets(err.Error(), pr)
}

func scrubSecrets(s string, pr nntp.Provider) string {
	for _, secret := range []string{pr.Host, pr.Username, pr.Password} {
		if secret != "" {
			s = strings.ReplaceAll(s, secret, "[redacted]")
		}
	}
	return s
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	b, err := json.Marshal(v)
	if err != nil {
		w.WriteHeader(http.StatusInternalServerError)
		return
	}
	b = append(b, '\n')
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_, _ = w.Write(b)
}

func writeError(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, api.Error{Error: msg})
}

type noticeHub struct {
	mu   sync.RWMutex
	subs map[chan api.Notice]struct{}
}

func newNoticeHub() *noticeHub {
	return &noticeHub{subs: make(map[chan api.Notice]struct{})}
}

func (hub *noticeHub) subscribe() chan api.Notice {
	ch := make(chan api.Notice, noticeBufSize)
	hub.mu.Lock()
	hub.subs[ch] = struct{}{}
	hub.mu.Unlock()
	return ch
}

func (hub *noticeHub) unsubscribe(ch chan api.Notice) {
	hub.mu.Lock()
	delete(hub.subs, ch)
	hub.mu.Unlock()
}

func (hub *noticeHub) broadcast(n api.Notice) {
	hub.mu.RLock()
	for ch := range hub.subs {
		select {
		case ch <- n:
		default:
			// Slow reader's buffer is full; drop for this subscriber rather than blocking others.
		}
	}
	hub.mu.RUnlock()
}
