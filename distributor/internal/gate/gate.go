// Package gate checks a copy's pieces before handing it to a backend, fetches its first pieces, and checks ahead while
// it plays.
package gate

import (
	"context"
	"log/slog"
	"math"
	"sync"
	"time"

	"kaiju/distributor/internal/api"
	"kaiju/distributor/internal/copies"
	"kaiju/distributor/internal/nntp"
	"kaiju/distributor/internal/settings"
)

const (
	firstPieceConcurrency = 8
	statWindowMult        = 4
	maxAheadInflight      = 4
)

type copyKey struct {
	reg *copies.Registry
	id  string
}

// Gate runs piece checks and check-ahead against one shared upstream pool.
type Gate struct {
	up  nntp.Upstream
	log *slog.Logger

	mu      sync.Mutex
	set     settings.Settings
	checked map[copyKey]map[string]struct{}
}

// New creates a Gate using the default settings until Configure is called.
func New(up nntp.Upstream, log *slog.Logger) *Gate {
	if log == nil {
		log = slog.New(slog.DiscardHandler)
	}
	return &Gate{
		up:      up,
		log:     log,
		set:     settings.Default(),
		checked: make(map[copyKey]map[string]struct{}),
	}
}

// Configure updates the gate's settings live. A Check or Ahead already under way keeps the numbers it started with.
func (g *Gate) Configure(set settings.Settings) {
	g.mu.Lock()
	g.set = set
	g.mu.Unlock()
}

func (g *Gate) settings() settings.Settings {
	g.mu.Lock()
	defer g.mu.Unlock()
	return g.set
}

func (g *Gate) pruneCheckedLocked() {
	for k := range g.checked {
		if _, _, ok := k.reg.Get(k.id); !ok {
			delete(g.checked, k)
		}
	}
}

func (g *Gate) resetChecked(reg *copies.Registry, id string) {
	g.mu.Lock()
	defer g.mu.Unlock()
	g.pruneCheckedLocked()
	g.checked[copyKey{reg: reg, id: id}] = make(map[string]struct{})
}

func (g *Gate) markChecked(reg *copies.Registry, id string, msgids ...string) {
	if len(msgids) == 0 {
		return
	}
	g.mu.Lock()
	defer g.mu.Unlock()
	key := copyKey{reg: reg, id: id}
	m := g.checked[key]
	if m == nil {
		m = make(map[string]struct{}, len(msgids))
		g.checked[key] = m
	}
	for _, mid := range msgids {
		m[mid] = struct{}{}
	}
}

func (g *Gate) snapshotChecked(reg *copies.Registry, id string) map[string]struct{} {
	g.mu.Lock()
	defer g.mu.Unlock()
	g.pruneCheckedLocked()
	src := g.checked[copyKey{reg: reg, id: id}]
	out := make(map[string]struct{}, len(src))
	for mid := range src {
		out[mid] = struct{}{}
	}
	return out
}

type statResult struct {
	msgid string
	ans   nntp.Answer
}

type aheadResult struct {
	idx int
	ans nntp.Answer
}

// Check runs the two-phase gate check on the copy registered under id. emit is called from Check's goroutine in order,
// ending with exactly one terminal event unless ctx ends first, in which case in-flight asks are cancelled and nothing
// more is emitted.
func (g *Gate) Check(ctx context.Context, reg *copies.Registry, id string, emit func(api.Event)) {
	if ctx.Err() != nil {
		return
	}
	start := time.Now()
	set := g.settings()

	sendEvent := func(ev api.Event) {
		if ctx.Err() != nil || emit == nil {
			return
		}
		ev.MS = time.Since(start).Milliseconds()
		g.log.Debug("gate event", "copy", id, "type", ev.Type, "yes", ev.Yes, "asked", ev.Asked, "ms", ev.MS, "reason", ev.Reason)
		emit(ev)
	}

	if reg == nil {
		sendEvent(api.Event{Type: api.EventIncomplete, Reason: "not_registered"})
		return
	}
	cp, _, ok := reg.Get(id)
	if !ok {
		sendEvent(api.Event{Type: api.EventIncomplete, Reason: "not_registered"})
		return
	}

	g.resetChecked(reg, id)

	pieces := dedup(cp.Pieces)
	firstPieces := dedup(cp.FirstPieces)

	episodes := max(1, cp.Episodes)
	gateTarget := min(len(pieces), set.GateThreshold*episodes)
	sendTarget := min(gateTarget, set.SendThreshold)

	gateSample := pickSample(pieces, gateTarget)
	sendSample := pickSample(gateSample, sendTarget)
	sendSet := make(map[string]struct{}, len(sendSample))
	for _, m := range sendSample {
		sendSet[m] = struct{}{}
	}
	tailSample := make([]string, 0, len(gateSample)-len(sendSample))
	for _, m := range gateSample {
		if _, inSend := sendSet[m]; !inSend {
			tailSample = append(tailSample, m)
		}
	}

	statWindow := max(1, statWindowMult*set.StatInflight)
	retryLate := set.RetryLate.D()

	var yes, asked int
	confirmed := make([]string, 0, len(gateSample)+len(firstPieces))
	flushConfirmed := func() {
		if len(confirmed) > 0 {
			g.markChecked(reg, id, confirmed...)
			confirmed = confirmed[:0]
		}
	}
	defer flushConfirmed()

	// Phase 1: check sendSample within SlowCopy.
	if len(sendSample) > 0 {
		p1Ctx, cancelP1 := context.WithCancel(ctx)
		limit := min(statWindow, len(sendSample))
		results := make(chan statResult, limit)
		var wg sync.WaitGroup
		next, inFlight := 0, 0

		launch := func() {
			for inFlight < limit && next < len(sendSample) {
				mid := sendSample[next]
				next++
				inFlight++
				asked++
				reqCtx, cancelReq := context.WithCancel(p1Ctx)
				p := g.up.Submit(reqCtx, nntp.Request{
					Verb:     nntp.STAT,
					MsgID:    mid,
					Priority: nntp.Check,
					Side:     nntp.KaijuSide,
				})
				wg.Add(1)
				go func(m string, pend *nntp.Pending, cancel context.CancelFunc) {
					defer wg.Done()
					results <- statResult{msgid: m, ans: g.waitStat(p1Ctx, m, pend, cancel, retryLate)}
				}(mid, p, cancelReq)
			}
		}

		slowTimer := time.NewTimer(set.SlowCopy.D())
		stopPhase1 := func() {
			slowTimer.Stop()
			cancelP1()
			wg.Wait()
		}

		launch()

		for inFlight > 0 {
			select {
			case <-ctx.Done():
				stopPhase1()
				return
			case <-slowTimer.C:
				stopPhase1()
				sendEvent(api.Event{Type: api.EventSlow, Yes: yes, Asked: asked, Reason: "slow_copy"})
				return
			case res := <-results:
				inFlight--
				if ctx.Err() != nil {
					stopPhase1()
					return
				}
				if res.ans.Present() {
					yes++
					confirmed = append(confirmed, res.msgid)
					launch()
					continue
				}
				stopPhase1()
				if res.ans.Missing() {
					reg.MarkMissing(res.msgid)
					reg.Set(id, func(s *copies.State) { s.Refused = true })
					sendEvent(api.Event{Type: api.EventBad, Yes: yes, Asked: asked, Reason: "missing_430"})
					return
				}
				sendEvent(api.Event{Type: api.EventIncomplete, Yes: yes, Asked: asked, Reason: incompleteReason(res.ans)})
				return
			}
		}
		stopPhase1()
	}

	if ctx.Err() != nil {
		return
	}
	flushConfirmed()
	reg.Set(id, func(s *copies.State) { s.Verified = true })
	sendEvent(api.Event{Type: api.EventSend, Yes: yes, Asked: asked})
	if ctx.Err() != nil {
		return
	}

	// Phase 2: check the remaining gate sample while fetching and holding the first pieces.
	if len(tailSample) > 0 || len(firstPieces) > 0 {
		p2Ctx, cancelP2 := context.WithCancel(ctx)
		statLimit := min(statWindow, len(tailSample))
		firstLimit := min(firstPieceConcurrency, len(firstPieces))
		statResults := make(chan statResult, max(1, statLimit))
		firstResults := make(chan statResult, max(1, firstLimit))
		var wg sync.WaitGroup

		tailNext, tailInFlight := 0, 0
		firstNext, firstInFlight := 0, 0

		launchTail := func() {
			for tailInFlight < statLimit && tailNext < len(tailSample) {
				mid := tailSample[tailNext]
				tailNext++
				tailInFlight++
				asked++
				reqCtx, cancelReq := context.WithCancel(p2Ctx)
				p := g.up.Submit(reqCtx, nntp.Request{
					Verb:     nntp.STAT,
					MsgID:    mid,
					Priority: nntp.Check,
					Side:     nntp.KaijuSide,
				})
				wg.Add(1)
				go func(m string, pend *nntp.Pending, cancel context.CancelFunc) {
					defer wg.Done()
					statResults <- statResult{msgid: m, ans: g.waitStat(p2Ctx, m, pend, cancel, retryLate)}
				}(mid, p, cancelReq)
			}
		}

		launchFirst := func() {
			for firstInFlight < firstLimit && firstNext < len(firstPieces) {
				mid := firstPieces[firstNext]
				firstNext++
				firstInFlight++
				p := g.up.Submit(p2Ctx, nntp.Request{
					Verb:     nntp.BODY,
					MsgID:    mid,
					Priority: nntp.Prepare,
					Side:     nntp.KaijuSide,
				})
				wg.Add(1)
				go func(m string, pend *nntp.Pending) {
					defer wg.Done()
					firstResults <- statResult{msgid: m, ans: nntp.Wait(p2Ctx, pend)}
				}(mid, p)
			}
		}

		stopPhase2 := func() {
			cancelP2()
			wg.Wait()
		}

		launchTail()
		launchFirst()

		for tailInFlight > 0 || firstInFlight > 0 {
			select {
			case <-ctx.Done():
				stopPhase2()
				return
			case res := <-statResults:
				tailInFlight--
				if ctx.Err() != nil {
					stopPhase2()
					return
				}
				if res.ans.Present() {
					yes++
					confirmed = append(confirmed, res.msgid)
					launchTail()
					continue
				}
				stopPhase2()
				if res.ans.Missing() {
					reg.MarkMissing(res.msgid)
					reg.Set(id, func(s *copies.State) { s.Refused = true })
					sendEvent(api.Event{Type: api.EventBad, Yes: yes, Asked: asked, Reason: "missing_430"})
					return
				}
				sendEvent(api.Event{Type: api.EventIncomplete, Yes: yes, Asked: asked, Reason: incompleteReason(res.ans)})
				return
			case res := <-firstResults:
				firstInFlight--
				if ctx.Err() != nil {
					stopPhase2()
					return
				}
				if res.ans.Present() && res.ans.Body != nil {
					reg.Hold(res.msgid, res.ans.Body)
					confirmed = append(confirmed, res.msgid)
					launchFirst()
					continue
				}
				stopPhase2()
				if res.ans.Missing() {
					reg.MarkMissing(res.msgid)
					reg.Set(id, func(s *copies.State) { s.Refused = true })
					sendEvent(api.Event{Type: api.EventBad, Yes: yes, Asked: asked, Reason: "first_piece_430"})
					return
				}
				sendEvent(api.Event{Type: api.EventIncomplete, Yes: yes, Asked: asked, Reason: incompleteReason(res.ans)})
				return
			}
		}
		stopPhase2()
	}

	if ctx.Err() != nil {
		return
	}
	flushConfirmed()
	sendEvent(api.Event{Type: api.EventGate, Yes: yes, Asked: asked})
}

// waitStat waits for a STAT pending request, hedging on another connection once it has been on the wire longer than
// retryLate. If one of the two resolves without an NNTP answer (Code 0), it waits for the other.
func (g *Gate) waitStat(ctx context.Context, msgid string, p1 *nntp.Pending, cancel1 context.CancelFunc, retryLate time.Duration) nntp.Answer {
	defer cancel1()

	select {
	case <-p1.Done():
		return p1.Answer()
	default:
	}

	if retryLate <= 0 {
		return nntp.Wait(ctx, p1)
	}

	select {
	case <-p1.Done():
		return p1.Answer()
	case <-ctx.Done():
		return nntp.Answer{Reason: "cancelled"}
	case <-p1.Sent():
	}

	for {
		select {
		case <-p1.Done():
			return p1.Answer()
		case <-ctx.Done():
			return nntp.Answer{Reason: "cancelled"}
		default:
		}

		wait := retryLate
		if sentAt := p1.LastActivity(); !sentAt.IsZero() {
			wait = retryLate - time.Since(sentAt)
		}
		if wait <= 0 {
			break
		}

		timer := time.NewTimer(wait)
		select {
		case <-p1.Done():
			timer.Stop()
			return p1.Answer()
		case <-ctx.Done():
			timer.Stop()
			return nntp.Answer{Reason: "cancelled"}
		case <-timer.C:
		}
	}

	ctx2, cancel2 := context.WithCancel(ctx)
	defer cancel2()
	p2 := g.up.Submit(ctx2, nntp.Request{
		Verb:     nntp.STAT,
		MsgID:    msgid,
		Priority: nntp.Check,
		Side:     nntp.KaijuSide,
		NotOn:    p1.Conn(),
	})

	select {
	case <-ctx.Done():
		return nntp.Answer{Reason: "cancelled"}
	case <-p1.Done():
		a1 := p1.Answer()
		if a1.Code != 0 {
			return a1
		}
		return nntp.Wait(ctx, p2)
	case <-p2.Done():
		a2 := p2.Answer()
		if a2.Code != 0 {
			return a2
		}
		return nntp.Wait(ctx, p1)
	}
}

// Ahead checks every piece of a playing copy that has not been asked yet, in file order at CheckAhead priority.
// It marks missing pieces via reg.MarkMissing, reports a "hole" notice once per contiguous missing run and a "big_hole"
// notice once when a run reaches BigHolePieces, and never refuses the copy.
func (g *Gate) Ahead(ctx context.Context, reg *copies.Registry, id string, notice func(api.Notice)) {
	if ctx.Err() != nil || reg == nil {
		return
	}
	set := g.settings()
	if !set.CheckAhead {
		return
	}
	cp, _, ok := reg.Get(id)
	if !ok || len(cp.Pieces) == 0 {
		return
	}

	alreadyPresent := g.snapshotChecked(reg, id)
	total := len(cp.Pieces)
	limit := min(maxAheadInflight, max(1, set.StatInflight))
	bigHole := max(1, set.BigHolePieces)

	aheadCtx, cancelAhead := context.WithCancel(ctx)
	results := make(chan aheadResult, limit)
	var wg sync.WaitGroup

	seen := make(map[string]struct{}, total)
	for mid := range alreadyPresent {
		seen[mid] = struct{}{}
	}

	pending := make(map[int]nntp.Answer, limit)
	submitted := make(map[int]bool, limit)

	nextSubmit, nextProcess, inFlight := 0, 0, 0
	var missing, runLen, runStart int
	var bigReported bool

	emitNotice := func(typ string) {
		if ctx.Err() != nil || notice == nil {
			return
		}
		notice(api.Notice{
			Type:    typ,
			Copy:    id,
			Missing: missing,
			At:      runStart,
			Of:      total,
		})
	}

	launch := func() {
		for inFlight < limit && nextSubmit < total {
			idx := nextSubmit
			mid := cp.Pieces[idx]
			nextSubmit++
			if _, ok := seen[mid]; ok {
				continue
			}
			seen[mid] = struct{}{}
			submitted[idx] = true
			inFlight++
			p := g.up.Submit(aheadCtx, nntp.Request{
				Verb:     nntp.STAT,
				MsgID:    mid,
				Priority: nntp.CheckAhead,
				Side:     nntp.KaijuSide,
			})
			wg.Add(1)
			go func(pos int, pend *nntp.Pending) {
				defer wg.Done()
				results <- aheadResult{idx: pos, ans: nntp.Wait(aheadCtx, pend)}
			}(idx, p)
		}
	}

	advance := func() bool {
		for nextProcess < nextSubmit {
			if ctx.Err() != nil {
				return false
			}
			if !submitted[nextProcess] {
				if _, wasPresent := alreadyPresent[cp.Pieces[nextProcess]]; wasPresent {
					runLen = 0
					bigReported = false
				}
				nextProcess++
				continue
			}
			ans, ready := pending[nextProcess]
			if !ready {
				return true
			}
			delete(pending, nextProcess)
			delete(submitted, nextProcess)
			mid := cp.Pieces[nextProcess]
			if ans.Present() {
				alreadyPresent[mid] = struct{}{}
				g.markChecked(reg, id, mid)
				runLen = 0
				bigReported = false
			} else if ans.Missing() {
				reg.MarkMissing(mid)
				missing++
				runLen++
				if runLen == 1 {
					runStart = nextProcess
					bigReported = false
					emitNotice("hole")
				}
				if runLen >= bigHole && !bigReported {
					bigReported = true
					emitNotice("big_hole")
				}
			} else {
				runLen = 0
				bigReported = false
			}
			nextProcess++
		}
		return true
	}

	stopAhead := func() {
		cancelAhead()
		wg.Wait()
	}

	launch()
	if !advance() {
		stopAhead()
		return
	}

	for inFlight > 0 {
		select {
		case <-ctx.Done():
			stopAhead()
			return
		case res := <-results:
			inFlight--
			if ctx.Err() != nil {
				stopAhead()
				return
			}
			pending[res.idx] = res.ans
			if !advance() {
				stopAhead()
				return
			}
			launch()
			if !advance() {
				stopAhead()
				return
			}
		}
	}
	stopAhead()
}

func incompleteReason(ans nntp.Answer) string {
	if ans.Code == 0 && ans.Reason != "" {
		return ans.Reason
	}
	return "provider_error"
}

func dedup(in []string) []string {
	if len(in) == 0 {
		return nil
	}
	seen := make(map[string]struct{}, len(in))
	out := make([]string, 0, len(in))
	for _, s := range in {
		if _, ok := seen[s]; ok {
			continue
		}
		seen[s] = struct{}{}
		out = append(out, s)
	}
	return out
}

// pickSample chooses count items spread evenly over msgids, including the first and last when count >= 2.
func pickSample(msgids []string, count int) []string {
	n := len(msgids)
	if count <= 0 || n == 0 {
		return nil
	}
	if count >= n {
		out := make([]string, n)
		copy(out, msgids)
		return out
	}
	if count == 1 {
		return []string{msgids[0]}
	}
	out := make([]string, 0, count)
	last := -1
	for i := range count {
		idx := int(math.Round(float64(i) * float64(n-1) / float64(count-1)))
		if idx <= last {
			idx = last + 1
		}
		out = append(out, msgids[idx])
		last = idx
	}
	return out
}
