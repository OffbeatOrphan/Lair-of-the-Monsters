package upstream

import (
	"time"

	"kaiju/distributor/internal/nntp"
)

// turn is one run of the scheduler: what there is to give away, and what each side has and wants. Check ahead counts
// for neither side, as it only gets what both leave.
type turn struct {
	idle   int // connections without work
	coming int // connections that will be: being opened, still to open, or only finishing what they have
	behind int // requests put behind another one in this run, for want of a connection of their own

	right    [2]int // connections a side may insist on while the other wants more too
	busy     [2]int // connections working for it
	waiting  [2]int // its requests in the queue
	awaiting [2]int // those of them left there for a coming connection
}

// mayTake: a side may have one of these free connections when that leaves the other side what it waits for by right.
func (t *turn) mayTake(side nntp.Side, free int) bool {
	if t.busy[side]+t.awaiting[side] < t.right[side] {
		return true
	}
	o := 1 - side
	return free > max(0, min(t.waiting[o]-t.awaiting[o], t.right[o]-t.busy[o]-t.awaiting[o]))
}

type outcome int

const (
	blocked outcome = iota
	sent
	awaits // a connection of its own is coming
)

// scheduleLocked hands out the connections. It runs after every change: a request, an answer, a connection gained or lost.
func (p *Pool) scheduleLocked() {
	if p.closed {
		return
	}
	p.serveLoginTestsLocked()
	if p.plan < 1 {
		return
	}

	t := p.newTurnLocked()
	for prio := nntp.Playback; prio < nntp.CheckAhead; prio++ {
		p.serveLocked(t, prio)
	}
	waiting := t.waiting[0] + t.waiting[1]
	p.openLackingLocked(waiting+t.behind, p.roomLocked())
	if waiting > 0 {
		p.makeWayLocked(t)
		return
	}

	if p.plan > 1 && p.slotsLocked()-t.idle == p.plan {
		// Check ahead keeps one connection free, so one of its own runs dry when the others need the rest.
		if c := p.leastBusyLocked(func(c *conn) bool { return c.usable() && c.ahead() }); c != nil {
			c.held = true
		}
	}
	t.behind = 0
	p.serveLocked(t, nntp.CheckAhead)
	spare := max(1, p.plan-1) - p.slotsLocked()
	p.openLackingLocked(p.waitingLocked(nntp.CheckAhead)+t.behind, min(spare, p.roomLocked()))
}

func (p *Pool) newTurnLocked() *turn {
	t := &turn{coming: p.opening + p.roomLocked()}
	var playing [2]int // playback's requests, in the queue or on a connection
	for side := range t.waiting {
		for prio := nntp.Playback; prio < nntp.CheckAhead; prio++ {
			for _, q := range p.queue[prio][side] {
				t.waiting[side] += len(q)
				if prio == nntp.Playback {
					playing[side] += len(q)
				}
			}
		}
	}
	for _, c := range p.conns {
		c.held = false
		switch {
		case !c.usable():
		case len(c.inflight) == 0:
			t.idle++
		case c.ahead():
			t.coming++
		default:
			t.busy[c.side]++
			playing[c.side] += c.urgency[nntp.Playback]
		}
	}
	p.setRightsLocked(t, playing)

	// A side that waits for what is its right gets it from the other: those of its connections that finish first get no
	// more work.
	for side := range t.waiting {
		o := 1 - side
		lacks := min(t.waiting[side], t.right[side]-t.busy[side]) - t.idle - t.coming
		t.coming += p.holdLocked(min(lacks, t.busy[o]-t.right[o]), func(c *conn) bool { return c.side == nntp.Side(o) })
	}
	return t
}

func (p *Pool) setRightsLocked(t *turn, playing [2]int) {
	t.right[nntp.KaijuSide], t.right[nntp.AltMountSide] = p.set.Split(p.plan)
	if p.plan == 1 {
		// One connection for both: they take turns, a pipeline each.
		t.right = [2]int{}
		side := p.lastSide
		if t.waiting[1-side] > 0 {
			side = 1 - side
		}
		for s := range playing {
			if playing[s] > 0 && playing[1-s] == 0 {
				side = nntp.Side(s)
			}
		}
		t.right[side] = 1
		return
	}
	for s := range playing {
		if playing[s] > 0 && playing[1-s] == 0 {
			t.right[s] = max(t.right[s], min(playing[s], p.plan-1))
			t.right[1-s] = min(t.right[1-s], p.plan-t.right[s])
		}
	}
}

// serveLocked places one priority's requests, the one asked first first.
func (p *Pool) serveLocked(t *turn, prio nntp.Priority) {
	var next, kept [2][kinds]int
	var stuck [2][kinds]bool
	for {
		var r *request
		var side nntp.Side
		var k kind
		for s := range p.queue[prio] {
			for i, q := range p.queue[prio][s] {
				if n := next[s][i]; !stuck[s][i] && n < len(q) && (r == nil || q[n].seq < r.seq) {
					r, side, k = q[n], nntp.Side(s), kind(i)
				}
			}
		}
		if r == nil {
			break
		}
		q := p.queue[prio][side][k]
		result := p.placeLocked(t, r)
		if result == blocked {
			// Nor can the rest of its line go out, unless the one connection it may not use is what it lacks. Its side's work
			// of the other kind, if less urgent or asked later, makes way.
			n := 1
			if r.NotOn == 0 {
				stuck[side][k] = true
				n = len(q) - next[side][k]
			}
			if prio != nntp.CheckAhead {
				p.holdLocked(n, func(c *conn) bool { return c.side == side && c.kind != k && c.id != r.NotOn })
			}
			if stuck[side][k] {
				continue
			}
		}
		if result != sent {
			q[kept[side][k]] = r
			kept[side][k]++
		}
		next[side][k]++
	}
	for s := range next {
		for k, n := range next[s] {
			if to := kept[s][k]; to < n {
				q := p.queue[prio][s][k]
				to += copy(q[to:], q[n:])
				clear(q[to:])
				p.queue[prio][s][k] = q[:to]
			}
		}
	}
}

func (p *Pool) placeLocked(t *turn, r *request) outcome {
	ahead := r.Priority == nntp.CheckAhead
	mayTake := t.mayTake(r.Side, t.idle)
	if ahead {
		// Spare connections only: one always stays free for who comes next.
		mayTake = p.plan == 1 || p.slotsLocked()-t.idle < p.plan-1
	}
	if t.idle > 0 && mayTake {
		if c := p.idleLocked(r); c != nil {
			p.sendLocked(t, c, r)
			t.idle--
			if !ahead {
				t.busy[r.Side]++
				p.lastSide = r.Side
			}
			return sent
		}
	}
	// STATs are small: one behind another goes out at once, and a new connection is opened all the same. A piece behind
	// another waits for all of it, so it rather waits for a coming connection.
	if ahead || r.kind == kindStat {
		if c := p.pipelineLocked(r); c != nil {
			p.sendLocked(t, c, r)
			t.behind++
			return sent
		}
	}
	if ahead {
		return blocked
	}
	if t.coming > 0 && t.mayTake(r.Side, t.coming) {
		t.coming--
		t.awaiting[r.Side]++
		return awaits
	}
	if r.kind != kindStat {
		if c := p.pipelineLocked(r); c != nil {
			p.sendLocked(t, c, r)
			return sent
		}
	}
	return blocked
}

func (p *Pool) sendLocked(t *turn, c *conn, r *request) {
	r.queued = false
	if r.Priority != nntp.CheckAhead {
		t.waiting[r.Side]--
	}
	c.sendLocked(r)
}

// idleLocked is a connection without work that this request may use. It is the first in the list each time, so the ones
// that are not needed reach idleLimit.
func (p *Pool) idleLocked(r *request) *conn {
	for _, c := range p.conns {
		if c.usable() && len(c.inflight) == 0 && c.id != r.NotOn {
			return c
		}
	}
	return nil
}

// pipelineLocked is the connection with the shortest pipeline that this request may join.
func (p *Pool) pipelineLocked(r *request) *conn {
	limit := p.set.PieceInflight
	if r.kind == kindStat {
		limit = p.set.StatInflight
	}
	ahead := r.Priority == nntp.CheckAhead
	return p.leastBusyLocked(func(c *conn) bool {
		n := len(c.inflight)
		return n > 0 && n < limit && c.usable() && !c.held && c.kind == r.kind && c.ahead() == ahead &&
			(ahead || c.side == r.Side) && c.id != r.NotOn
	})
}

func (p *Pool) leastBusyLocked(fits func(*conn) bool) *conn {
	var best *conn
	for _, c := range p.conns {
		if fits(c) && (best == nil || len(c.inflight) < len(best.inflight)) {
			best = c
		}
	}
	return best
}

// holdLocked keeps up to n working connections from being refilled, those that finish first, and says how many.
func (p *Pool) holdLocked(n int, whose func(*conn) bool) int {
	held := 0
	for ; held < n; held++ {
		c := p.leastBusyLocked(func(c *conn) bool {
			return c.usable() && !c.held && len(c.inflight) > 0 && !c.ahead() && whose(c)
		})
		if c == nil {
			break
		}
		c.held = true
	}
	return held
}

// roomLocked is how many connections may be opened now. After a failed login there is one try at a time, after a pause.
func (p *Pool) roomLocked() int {
	if len(p.loginTests) > 0 || time.Now().Before(p.pauseUntil) {
		return 0
	}
	room := p.plan - p.slotsLocked()
	if p.fails > 0 {
		room = min(room, 1-p.opening)
	}
	return max(0, room)
}

// openLackingLocked opens a connection for each of wanted requests that has none coming.
func (p *Pool) openLackingLocked(wanted, room int) {
	for n := min(wanted-p.opening, room); n > 0; n-- {
		p.openOneLocked()
	}
}

// makeWayLocked helps a request that may not go out on the one connection that is free, when no other can be opened
// beside it: that one is closed for a new one.
func (p *Pool) makeWayLocked(t *turn) {
	if t.idle == 0 || t.coming > 0 || p.slotsLocked() < p.plan || p.fails > 0 {
		return
	}
	for prio := nntp.Playback; prio < nntp.CheckAhead; prio++ {
		for _, side := range p.queue[prio] {
			for _, q := range side {
				for _, r := range q {
					for _, c := range p.conns {
						if c.id == r.NotOn && c.usable() && len(c.inflight) == 0 {
							c.retireLocked()
							return
						}
					}
				}
			}
		}
	}
}

func (p *Pool) waitingLocked(prio nntp.Priority) int {
	n := 0
	for _, side := range p.queue[prio] {
		for _, q := range side {
			n += len(q)
		}
	}
	return n
}

// serveLoginTestsLocked gives login tests their place. When the plan is full, a connection is retired for each.
func (p *Pool) serveLoginTestsLocked() {
	for len(p.loginTests) > 0 && (!p.configured || p.slotsLocked() < p.plan) {
		close(p.loginTests[0])
		p.loginTests = p.loginTests[1:]
		p.testing++
		p.countLocked()
	}
	lacks := len(p.loginTests) - p.leaving
	for _, c := range p.conns {
		if !c.usable() {
			lacks--
		}
	}
	p.retireLocked(lacks)
}
