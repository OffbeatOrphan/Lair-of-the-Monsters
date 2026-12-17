// Package server serves NNTP doors for downstream clients (AltMount with its
// guards, and Kaiju as a plain pass-through) backed by one shared upstream pool.
package server

import (
	"context"
	"crypto/subtle"
	"log/slog"
	"net"
	"sync"
	"time"

	"kaiju/distributor/internal/api"
	"kaiju/distributor/internal/copies"
	"kaiju/distributor/internal/nntp"
	"kaiju/distributor/internal/settings"
)

const (
	altmountAttemptWindow = 2 * time.Second
	quietZoneMargin       = 5 * time.Millisecond
	lateKeepTTL           = 30 * time.Second
	maxKeptEntries        = 64
	refusalPollInterval   = 10 * time.Millisecond
	pipelineBuffer        = 256
)

// Door describes one NNTP listening door.
type Door struct {
	Name   string // "altmount" | "kaiju"
	Listen string // host:port
	Side   nntp.Side
	Guards bool             // true for altmount: all guards on; false for kaiju: plain pass-through at nntp.Check
	Copies *copies.Registry // this backend's copies
}

// Server owns open NNTP doors, live configuration, and per-door state.
type Server struct {
	up  nntp.Upstream
	log *slog.Logger

	ctx    context.Context
	cancel context.CancelFunc
	wg     sync.WaitGroup

	cfgMu      sync.RWMutex
	configured bool
	set        settings.Settings
	logins     map[string]api.Login

	mu        sync.Mutex
	closed    bool
	listeners []net.Listener
	conns     map[net.Conn]struct{}
}

// New creates a Server backed by up. Logins are refused with 481 until Configure is called.
func New(up nntp.Upstream, log *slog.Logger) *Server {
	if log == nil {
		log = slog.New(slog.DiscardHandler)
	}
	ctx, cancel := context.WithCancel(context.Background())
	return &Server{
		up:     up,
		log:    log,
		ctx:    ctx,
		cancel: cancel,
		set:    settings.Default(),
		conns:  make(map[net.Conn]struct{}),
	}
}

// Configure applies settings and door logins live. Before Configure is called,
// every AUTHINFO PASS attempt is answered 481.
func (s *Server) Configure(set settings.Settings, logins map[string]api.Login) {
	cloned := make(map[string]api.Login, len(logins))
	for k, v := range logins {
		cloned[k] = v
	}
	s.cfgMu.Lock()
	s.set = set
	s.logins = cloned
	s.configured = true
	s.cfgMu.Unlock()
}

func (s *Server) settings() settings.Settings {
	s.cfgMu.RLock()
	set := s.set
	s.cfgMu.RUnlock()
	return set
}

func (s *Server) checkLogin(doorName, user, pass string) bool {
	s.cfgMu.RLock()
	configured := s.configured
	want, ok := s.logins[doorName]
	s.cfgMu.RUnlock()
	if !configured || !ok {
		return false
	}
	userOK := subtle.ConstantTimeCompare([]byte(user), []byte(want.Username)) == 1
	passOK := subtle.ConstantTimeCompare([]byte(pass), []byte(want.Password)) == 1
	return userOK && passOK
}

// Open starts listening for NNTP connections on d.Listen and returns the bound address.
func (s *Server) Open(d Door) (net.Addr, error) {
	ln, err := net.Listen("tcp", d.Listen)
	if err != nil {
		return nil, err
	}
	s.mu.Lock()
	if s.closed {
		s.mu.Unlock()
		_ = ln.Close()
		return nil, net.ErrClosed
	}
	s.listeners = append(s.listeners, ln)
	s.wg.Add(1)
	s.mu.Unlock()

	ds := newDoorState(s, d)
	go s.acceptLoop(ln, ds)
	return ln.Addr(), nil
}

// Close stops all listeners, closes active client connections, cancels detached
// upstream work, and waits for all goroutines to finish.
func (s *Server) Close() {
	s.mu.Lock()
	if s.closed {
		s.mu.Unlock()
		s.wg.Wait()
		return
	}
	s.closed = true
	listeners := s.listeners
	s.listeners = nil
	conns := make([]net.Conn, 0, len(s.conns))
	for c := range s.conns {
		conns = append(conns, c)
	}
	s.mu.Unlock()

	s.cancel()
	for _, ln := range listeners {
		_ = ln.Close()
	}
	for _, c := range conns {
		_ = c.Close()
	}
	s.wg.Wait()
}

func (s *Server) acceptLoop(ln net.Listener, ds *doorState) {
	defer s.wg.Done()
	for {
		conn, err := ln.Accept()
		if err != nil {
			return
		}
		if !s.startConn(conn, ds) {
			_ = conn.Close()
			return
		}
	}
}

func (s *Server) startConn(conn net.Conn, ds *doorState) bool {
	s.mu.Lock()
	if s.closed {
		s.mu.Unlock()
		return false
	}
	s.conns[conn] = struct{}{}
	s.wg.Add(1)
	s.mu.Unlock()

	go func() {
		defer s.wg.Done()
		defer s.untrackConn(conn)
		s.serveConn(conn, ds)
	}()
	return true
}

func (s *Server) untrackConn(c net.Conn) {
	s.mu.Lock()
	delete(s.conns, c)
	s.mu.Unlock()
}

// doorState holds per-door coalescing and late-kept answer state (used when Door.Guards is true).
type doorState struct {
	srv  *Server
	door Door

	mu         sync.Mutex
	inflight   map[inflightKey]*inflightReq
	keptBodies keptCache
	keptOther  keptCache
}

type inflightKey struct {
	verb  nntp.Verb
	msgid string
}

type inflightReq struct {
	key       inflightKey
	pending   *nntp.Pending
	cancel    context.CancelFunc
	waiters   int
	done      bool
	delivered bool
	cancelled bool
}

type leaveReason int

const (
	leaveDelivered leaveReason = iota
	leaveTimeout
	leaveDisconnect
	leaveRefused
)

func newDoorState(srv *Server, d Door) *doorState {
	return &doorState{
		srv:        srv,
		door:       d,
		inflight:   make(map[inflightKey]*inflightReq),
		keptBodies: keptCache{max: maxKeptEntries},
		keptOther:  keptCache{max: maxKeptEntries},
	}
}

func (d *doorState) piece(msgid string) copies.Piece {
	if d.door.Copies == nil {
		return copies.Piece{}
	}
	return d.door.Copies.Piece(msgid)
}

func (d *doorState) isRefused(msgid string) bool {
	if d.door.Copies == nil {
		return false
	}
	return d.door.Copies.Piece(msgid).State.Refused
}

func (d *doorState) markMissing(msgid string) {
	if d.door.Copies != nil {
		d.door.Copies.MarkMissing(msgid)
	}
}

// acquireInflight returns a cached late answer if one is available, or attaches the
// caller as a waiter to an existing or newly submitted upstream request.
func (d *doorState) acquireInflight(verb nntp.Verb, msgid string, prio nntp.Priority) (cached nntp.Answer, ok bool, in *inflightReq) {
	key := inflightKey{verb: verb, msgid: msgid}
	now := time.Now()

	d.mu.Lock()
	if verb == nntp.BODY {
		if ans, found := d.keptBodies.take(key, now); found {
			d.mu.Unlock()
			return ans, true, nil
		}
	}
	if ans, found := d.keptOther.take(key, now); found {
		d.mu.Unlock()
		return ans, true, nil
	}
	if existing := d.inflight[key]; existing != nil && !existing.done && !existing.cancelled {
		existing.waiters++
		d.mu.Unlock()
		return nntp.Answer{}, false, existing
	}

	reqCtx, cancel := context.WithCancel(d.srv.ctx)
	p := d.srv.up.Submit(reqCtx, nntp.Request{
		Verb:     verb,
		MsgID:    msgid,
		Priority: prio,
		Side:     d.door.Side,
	})
	in = &inflightReq{
		key:     key,
		pending: p,
		cancel:  cancel,
		waiters: 1,
	}
	d.inflight[key] = in
	d.srv.wg.Add(1)
	d.mu.Unlock()

	go d.finishInflight(in)
	return nntp.Answer{}, false, in
}

func (d *doorState) finishInflight(in *inflightReq) {
	defer d.srv.wg.Done()
	select {
	case <-in.pending.Done():
	case <-d.srv.ctx.Done():
		in.cancel()
		return
	}
	ans := in.pending.Answer()

	if ans.Missing() {
		d.markMissing(in.key.msgid)
	}

	d.mu.Lock()
	in.done = true
	if d.inflight[in.key] == in {
		delete(d.inflight, in.key)
	}
	keep := in.waiters == 0 && !in.delivered && !in.cancelled
	if keep {
		d.maybeKeepLocked(in.key, ans)
	}
	d.mu.Unlock()

	in.cancel()
}

func (d *doorState) leaveInflight(in *inflightReq, reason leaveReason) {
	var cancelFn context.CancelFunc

	d.mu.Lock()
	in.waiters--
	switch reason {
	case leaveDelivered:
		in.delivered = true
	case leaveRefused:
		if !in.done && in.waiters == 0 {
			in.cancelled = true
			if d.inflight[in.key] == in {
				delete(d.inflight, in.key)
			}
			cancelFn = in.cancel
		}
	case leaveDisconnect:
		if in.done {
			if in.waiters == 0 && !in.delivered && !in.cancelled {
				d.maybeKeepLocked(in.key, in.pending.Answer())
			}
		} else if in.waiters == 0 {
			// Give up upstream unless a BODY is already on its way from the provider.
			bodyComing := in.key.verb == nntp.BODY && (pendingSent(in.pending) || !in.pending.LastActivity().IsZero())
			if !bodyComing {
				in.cancelled = true
				if d.inflight[in.key] == in {
					delete(d.inflight, in.key)
				}
				cancelFn = in.cancel
			}
		}
	case leaveTimeout:
		// Keep upstream alive so the retry coalesces or hits the 30 s cache.
		if in.done && in.waiters == 0 && !in.delivered && !in.cancelled {
			d.maybeKeepLocked(in.key, in.pending.Answer())
		}
	}
	d.mu.Unlock()

	if cancelFn != nil {
		cancelFn()
	}
}

func (d *doorState) keepAfterWriteError(verb nntp.Verb, msgid string, ans nntp.Answer) {
	d.mu.Lock()
	d.maybeKeepLocked(inflightKey{verb: verb, msgid: msgid}, ans)
	d.mu.Unlock()
}

func (d *doorState) maybeKeepLocked(key inflightKey, ans nntp.Answer) {
	if !ans.Present() && !ans.Missing() {
		return
	}
	if key.verb != nntp.STAT && ans.Present() && ans.Body == nil {
		return
	}
	if p := d.piece(key.msgid); p.State.Refused || (ans.Missing() && p.CopyID != "") {
		// Refused copies always answer 430; registered missing pieces are already remembered by MarkMissing.
		return
	}
	if key.verb == nntp.BODY && ans.Present() {
		d.keptBodies.put(key, ans, time.Now())
		return
	}
	d.keptOther.put(key, ans, time.Now())
}

func pendingSent(p *nntp.Pending) bool {
	select {
	case <-p.Sent():
		return true
	default:
		return false
	}
}

// keptCache is a FIFO-evicting TTL cache bounded to max entries.
type keptCache struct {
	max     int
	entries []keptEntry
}

type keptEntry struct {
	key      inflightKey
	ans      nntp.Answer
	storedAt time.Time
}

func (c *keptCache) prune(now time.Time) {
	cut := 0
	for cut < len(c.entries) && now.Sub(c.entries[cut].storedAt) > lateKeepTTL {
		cut++
	}
	if cut > 0 {
		copy(c.entries, c.entries[cut:])
		for i := len(c.entries) - cut; i < len(c.entries); i++ {
			c.entries[i] = keptEntry{}
		}
		c.entries = c.entries[:len(c.entries)-cut]
	}
}

func (c *keptCache) take(key inflightKey, now time.Time) (nntp.Answer, bool) {
	c.prune(now)
	for i, e := range c.entries {
		if e.key == key {
			ans := e.ans
			copy(c.entries[i:], c.entries[i+1:])
			c.entries[len(c.entries)-1] = keptEntry{}
			c.entries = c.entries[:len(c.entries)-1]
			return ans, true
		}
	}
	return nntp.Answer{}, false
}

func (c *keptCache) put(key inflightKey, ans nntp.Answer, now time.Time) {
	c.prune(now)
	for i, e := range c.entries {
		if e.key == key {
			copy(c.entries[i:], c.entries[i+1:])
			c.entries[len(c.entries)-1] = keptEntry{}
			c.entries = c.entries[:len(c.entries)-1]
			break
		}
	}
	if len(c.entries) >= c.max {
		copy(c.entries, c.entries[1:])
		c.entries[len(c.entries)-1] = keptEntry{}
		c.entries = c.entries[:len(c.entries)-1]
	}
	c.entries = append(c.entries, keptEntry{key: key, ans: ans, storedAt: now})
}
