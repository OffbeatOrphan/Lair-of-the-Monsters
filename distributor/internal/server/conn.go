package server

import (
	"bufio"
	"context"
	"fmt"
	"net"
	"strings"
	"sync"
	"time"

	"kaiju/distributor/internal/nntp"
)

var (
	replyGreeting     = []byte("200 Codename: Kaiju Distributor ready\r\n")
	replyBye          = []byte("205 bye\r\n")
	replyUserOK       = []byte("381 password required\r\n")
	replyAuthOK       = []byte("281 authentication accepted\r\n")
	replyAuthFailed   = []byte("481 authentication failed\r\n")
	replyModeReader   = []byte("200 reader mode\r\n")
	replyCapabilities = []byte("101 capabilities\r\nVERSION 2\r\nREADER\r\nAUTHINFO USER\r\n.\r\n")
	replyMissing430   = []byte("430 no such article\r\n")
	replyTempFail436  = []byte("436 temporary failure, try again later\r\n")
	replyUnknownCmd   = []byte("500 command not recognized\r\n")
	replySyntaxErr    = []byte("501 syntax error\r\n")
)

type reply struct {
	status    []byte
	body      []byte // immutable Answer.Body or held bytes; written straight without copying
	quietZone bool   // eligible for AltMount's 2 s quiet-zone hold
	keepAns   *nntp.Answer
}

type replySlot struct {
	done   chan struct{}
	readAt time.Time
	msgid  string
	verb   nntp.Verb
	rep    reply
}

func (r *replySlot) resolve(rep reply) {
	r.rep = rep
	close(r.done)
}

func readySlot(status []byte) *replySlot {
	s := &replySlot{done: make(chan struct{})}
	s.resolve(reply{status: status})
	return s
}

func (s *Server) serveConn(conn net.Conn, ds *doorState) {
	defer func() { _ = conn.Close() }()

	if _, err := conn.Write(replyGreeting); err != nil {
		return
	}

	connCtx, connCancel := context.WithCancel(s.ctx)
	defer connCancel()

	replies := make(chan *replySlot, pipelineBuffer)
	writerDone := make(chan struct{})
	go func() {
		defer close(writerDone)
		s.writeLoop(connCtx, connCancel, conn, ds, replies)
	}()

	var connWG sync.WaitGroup
	enqueue := func(slot *replySlot) bool {
		select {
		case replies <- slot:
			return true
		case <-connCtx.Done():
			return false
		}
	}

	br := bufio.NewReaderSize(conn, 8192)
	var authUser string
	var hasUser bool
	gracefulQuit := false

	for {
		raw, err := br.ReadString('\n')
		if len(raw) == 0 && err != nil {
			break
		}
		readAt := time.Now()
		line := strings.TrimRight(raw, "\r\n")
		verb, rest := splitFirstWord(line)
		if verb == "" {
			if err != nil {
				break
			}
			continue
		}

		switch strings.ToUpper(verb) {
		case "QUIT":
			enqueue(readySlot(replyBye))
			gracefulQuit = true
			goto doneReading

		case "AUTHINFO":
			sub, arg := splitFirstWord(rest)
			switch strings.ToUpper(sub) {
			case "USER":
				authUser = arg
				hasUser = true
				if !enqueue(readySlot(replyUserOK)) {
					goto doneReading
				}
			case "PASS":
				ok := hasUser && s.checkLogin(ds.door.Name, authUser, arg)
				authUser = ""
				hasUser = false
				resp := replyAuthFailed
				if ok {
					resp = replyAuthOK
				}
				if !enqueue(readySlot(resp)) {
					goto doneReading
				}
			default:
				if !enqueue(readySlot(replyUnknownCmd)) {
					goto doneReading
				}
			}

		case "CAPABILITIES":
			if !enqueue(readySlot(replyCapabilities)) {
				goto doneReading
			}

		case "MODE":
			sub, _ := splitFirstWord(rest)
			resp := replyUnknownCmd
			if strings.EqualFold(sub, "READER") {
				resp = replyModeReader
			}
			if !enqueue(readySlot(resp)) {
				goto doneReading
			}

		case "DATE":
			line := fmt.Sprintf("111 %s\r\n", time.Now().UTC().Format("20060102150405"))
			if !enqueue(readySlot([]byte(line))) {
				goto doneReading
			}

		case "GROUP":
			group, _ := splitFirstWord(rest)
			if group == "" {
				if !enqueue(readySlot(replySyntaxErr)) {
					goto doneReading
				}
			} else {
				line := fmt.Sprintf("211 0 0 0 %s\r\n", group)
				if !enqueue(readySlot([]byte(line))) {
					goto doneReading
				}
			}

		case "STAT", "HEAD", "BODY", "ARTICLE":
			arg, _ := splitFirstWord(rest)
			msgid := strings.Trim(arg, "<>")
			if msgid == "" {
				if !enqueue(readySlot(replySyntaxErr)) {
					goto doneReading
				}
			} else {
				nv := nntp.Verb(strings.ToUpper(verb))
				slot := &replySlot{
					done:   make(chan struct{}),
					readAt: readAt,
					msgid:  msgid,
					verb:   nv,
				}
				if !enqueue(slot) {
					goto doneReading
				}
				if ds.door.Guards {
					s.startGuarded(connCtx, &connWG, ds, slot)
				} else {
					s.startPlain(connCtx, &connWG, ds, slot)
				}
			}

		default:
			if !enqueue(readySlot(replyUnknownCmd)) {
				goto doneReading
			}
		}

		if err != nil {
			break
		}
	}

doneReading:
	if !gracefulQuit {
		connCancel()
	}
	close(replies)
	<-writerDone
	connCancel()
	connWG.Wait()
}

func (s *Server) startPlain(connCtx context.Context, wg *sync.WaitGroup, ds *doorState, slot *replySlot) {
	reqCtx, reqCancel := context.WithCancel(connCtx)
	p := s.up.Submit(reqCtx, nntp.Request{
		Verb:     slot.verb,
		MsgID:    slot.msgid,
		Priority: nntp.Check,
		Side:     ds.door.Side,
	})

	wg.Add(1)
	go func() {
		defer wg.Done()
		defer reqCancel()
		ans := nntp.Wait(connCtx, p)
		if connCtx.Err() != nil {
			return
		}
		slot.resolve(mapAnswer(slot.verb, slot.msgid, ans, false))
	}()
}

func (s *Server) startGuarded(connCtx context.Context, wg *sync.WaitGroup, ds *doorState, slot *replySlot) {
	p := ds.piece(slot.msgid)
	if p.State.Refused || p.Missing {
		slot.resolve(reply{status: replyMissing430})
		return
	}
	if slot.verb == nntp.STAT && p.CopyID != "" && p.State.Verified && !p.Extra {
		slot.resolve(reply{status: statusLine(nntp.STAT, slot.msgid)})
		return
	}
	if slot.verb == nntp.BODY && p.Held != nil {
		slot.resolve(reply{status: statusLine(nntp.BODY, slot.msgid), body: p.Held})
		return
	}

	prio := nntp.Prepare
	if p.CopyID != "" && p.State.Playing {
		prio = nntp.Playback
	}

	cached, ok, in := ds.acquireInflight(slot.verb, slot.msgid, prio)
	if ok {
		if cached.Missing() {
			ds.markMissing(slot.msgid)
		}
		slot.resolve(mapAnswer(slot.verb, slot.msgid, cached, true))
		return
	}

	silent := s.settings().SilentProvider.D()
	wg.Add(1)
	go func() {
		defer wg.Done()
		ans, reason := s.waitForInflight(connCtx, ds, in, slot.readAt, silent)
		ds.leaveInflight(in, reason)
		switch reason {
		case leaveDisconnect:
			return
		case leaveRefused:
			slot.resolve(reply{status: replyMissing430})
		case leaveTimeout:
			slot.resolve(reply{status: replyTempFail436})
		case leaveDelivered:
			if ans.Missing() {
				ds.markMissing(slot.msgid)
			}
			slot.resolve(mapAnswer(slot.verb, slot.msgid, ans, true))
		}
	}()
}

func (s *Server) waitForInflight(connCtx context.Context, ds *doorState, in *inflightReq, readAt time.Time, silent time.Duration) (nntp.Answer, leaveReason) {
	p := in.pending

	// Fast path if already resolved.
	select {
	case <-p.Done():
		if connCtx.Err() != nil {
			return nntp.Answer{}, leaveDisconnect
		}
		if ds.isRefused(in.key.msgid) {
			return nntp.Answer{}, leaveRefused
		}
		return p.Answer(), leaveDelivered
	default:
	}

	sentCh := p.Sent()
	var sentObserved bool
	var sentConn int64
	var sentAt time.Time
	select {
	case <-sentCh:
		sentObserved = true
		sentCh = nil
		sentConn = p.Conn()
		sentAt = p.LastActivity()
	default:
	}

	deadline := readAt.Add(silent)
	timer := time.NewTimer(max(0, time.Until(deadline)))
	defer timer.Stop()

	var refuseCh <-chan time.Time
	if ds.door.Copies != nil {
		tk := time.NewTicker(refusalPollInterval)
		defer tk.Stop()
		refuseCh = tk.C
	}

	for {
		select {
		case <-p.Done():
			if connCtx.Err() != nil {
				return nntp.Answer{}, leaveDisconnect
			}
			if ds.isRefused(in.key.msgid) {
				return nntp.Answer{}, leaveRefused
			}
			return p.Answer(), leaveDelivered

		case <-connCtx.Done():
			return nntp.Answer{}, leaveDisconnect

		case <-sentCh:
			sentObserved = true
			sentCh = nil
			sentConn = p.Conn()
			sentAt = p.LastActivity()

		case <-refuseCh:
			if ds.isRefused(in.key.msgid) {
				return nntp.Answer{}, leaveRefused
			}
			if sentObserved {
				if c := p.Conn(); c != sentConn {
					sentConn = c
					sentAt = p.LastActivity()
				}
			}

		case <-timer.C:
			if ds.isRefused(in.key.msgid) {
				return nntp.Answer{}, leaveRefused
			}
			now := time.Now()
			act := p.LastActivity()
			conn := p.Conn()
			hasProgress := false
			if !sentObserved {
				// Sent() never closed; non-zero activity can only come from Progress().
				hasProgress = !act.IsZero()
			} else if conn == sentConn {
				// Activity advancing after MarkSent on the same connection means Progress().
				hasProgress = act.After(sentAt)
			} else {
				sentConn = conn
				sentAt = act
			}
			if hasProgress && in.key.verb != nntp.STAT {
				if next := act.Add(silent); next.After(now) {
					timer.Reset(next.Sub(now))
					continue
				}
			}
			return nntp.Answer{}, leaveTimeout
		}
	}
}

func (s *Server) writeLoop(connCtx context.Context, connCancel context.CancelFunc, conn net.Conn, ds *doorState, replies <-chan *replySlot) {
	for slot := range replies {
		select {
		case <-slot.done:
		case <-connCtx.Done():
			return
		}
		if connCtx.Err() != nil {
			return
		}

		rep := slot.rep
		if ds.door.Guards && slot.msgid != "" && ds.isRefused(slot.msgid) {
			rep = reply{status: replyMissing430}
		}

		if ds.door.Guards && rep.quietZone {
			if !s.holdQuietZone(connCtx, ds, slot, &rep) {
				return
			}
		}

		// Status line goes out in a write of its own before the body (TCP_NODELAY is Go's default).
		if _, err := conn.Write(rep.status); err != nil {
			if ds.door.Guards && rep.keepAns != nil {
				ds.keepAfterWriteError(slot.verb, slot.msgid, *rep.keepAns)
			}
			connCancel()
			_ = conn.Close()
			return
		}
		if rep.body != nil {
			if _, err := conn.Write(rep.body); err != nil {
				if ds.door.Guards && rep.keepAns != nil {
					ds.keepAfterWriteError(slot.verb, slot.msgid, *rep.keepAns)
				}
				connCancel()
				_ = conn.Close()
				return
			}
		}
	}
}

// holdQuietZone delays an answer whose first byte would land within quiet_zone_ms of
// AltMount's 2 s attempt window until just past it. Returns false if connCtx ended.
func (s *Server) holdQuietZone(connCtx context.Context, ds *doorState, slot *replySlot, rep *reply) bool {
	half := time.Duration(s.settings().QuietZoneMS) * time.Millisecond
	if half <= 0 {
		return true
	}
	now := time.Now()
	elapsed := now.Sub(slot.readAt)
	if elapsed < altmountAttemptWindow-half || elapsed > altmountAttemptWindow+half {
		return true
	}
	target := slot.readAt.Add(altmountAttemptWindow + half + quietZoneMargin)
	wait := target.Sub(now)
	if wait <= 0 {
		return true
	}

	timer := time.NewTimer(wait)
	defer timer.Stop()

	var refuseCh <-chan time.Time
	if ds.door.Copies != nil && slot.msgid != "" {
		tk := time.NewTicker(refusalPollInterval)
		defer tk.Stop()
		refuseCh = tk.C
	}

	for {
		select {
		case <-timer.C:
			if slot.msgid != "" && ds.isRefused(slot.msgid) {
				*rep = reply{status: replyMissing430}
			}
			return true
		case <-refuseCh:
			if ds.isRefused(slot.msgid) {
				*rep = reply{status: replyMissing430}
				return true
			}
		case <-connCtx.Done():
			return false
		}
	}
}

func mapAnswer(verb nntp.Verb, msgid string, ans nntp.Answer, guarded bool) reply {
	if ans.Present() {
		if verb == nntp.STAT {
			return reply{status: statusLine(verb, msgid), quietZone: guarded}
		}
		if ans.Body == nil {
			return reply{status: replyTempFail436}
		}
		rep := reply{status: statusLine(verb, msgid), body: ans.Body, quietZone: guarded}
		if guarded && verb == nntp.BODY {
			a := ans
			rep.keepAns = &a
		}
		return rep
	}
	if ans.Missing() {
		return reply{status: replyMissing430}
	}
	// Never 502, never unconfirmed 430.
	return reply{status: replyTempFail436}
}

func statusLine(verb nntp.Verb, msgid string) []byte {
	code := 222
	switch verb {
	case nntp.ARTICLE:
		code = 220
	case nntp.HEAD:
		code = 221
	case nntp.BODY:
		code = 222
	case nntp.STAT:
		code = 223
	}
	return fmt.Appendf(nil, "%d 0 <%s>\r\n", code, msgid)
}

// splitFirstWord splits the first whitespace-delimited token and returns it along
// with the remainder after a single run of whitespace (preserving internal spaces).
func splitFirstWord(s string) (word, rest string) {
	s = strings.TrimLeft(s, " \t")
	if s == "" {
		return "", ""
	}
	i := strings.IndexAny(s, " \t")
	if i < 0 {
		return s, ""
	}
	return s[:i], strings.TrimLeft(s[i:], " \t")
}
