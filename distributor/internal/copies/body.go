package copies

import (
	"context"
	"slices"
	"time"

	"kaiju/distributor/internal/nntp"
)

const (
	// A body read while no copy holds its piece is kept this long for a copy registered after it, the newest looseMost
	// bytes of them: more than the first pieces of the largest set seen (210 parts, 166 MB).
	looseFor  = time.Minute
	looseMost = 256 << 20
)

// reading is a body under way from the provider, for everyone who waits for it.
type reading struct {
	waiters int // Registry.mu guards it
	cancel  context.CancelFunc
	done    chan struct{}
	answer  nntp.Answer // once done
}

// loose is a body no registered copy holds.
type loose struct {
	msgid string
	body  []byte
	at    time.Time
}

// Body reads a piece's body for Codename: Kaiju itself (the gate, Unscramble), so that a first piece is downloaded once:
// it is given from what is held, or by the download under way, else asked of up, and then held for the backend. A piece
// of a copy that is not one of its first is only asked for. A 430 goes to who waited for it and is not remembered here:
// who asks again asks the provider.
func (r *Registry) Body(ctx context.Context, up nntp.Upstream, req nntp.Request) nntp.Answer {
	req.Verb = nntp.BODY
	for {
		r.mu.Lock()
		if r.owner[req.MsgID] != "" && !r.first[req.MsgID] {
			r.mu.Unlock()
			return nntp.Wait(ctx, up.Submit(ctx, req))
		}
		if body := r.bodyLocked(req.MsgID); body != nil {
			r.mu.Unlock()
			return nntp.Answer{Code: 222, MsgID: req.MsgID, Body: body}
		}
		rd, joined := r.readings[req.MsgID]
		if !joined {
			rd = r.readLocked(up, req)
		}
		rd.waiters++
		r.mu.Unlock()

		select {
		case <-rd.done:
		case <-ctx.Done():
			r.leave(req.MsgID, rd)
			return nntp.Answer{Reason: "cancelled"}
		}
		if ans := rd.answer; !joined || ans.Missing() || ans.Present() && ans.Body != nil {
			return ans
		}
		// The other's download failed, which says nothing of the piece: ask for it.
	}
}

// readLocked starts a download. It goes on for as long as someone waits for it.
func (r *Registry) readLocked(up nntp.Upstream, req nntp.Request) *reading {
	ctx, cancel := context.WithCancel(context.Background())
	rd := &reading{cancel: cancel, done: make(chan struct{})}
	r.readings[req.MsgID] = rd
	owned := r.owner[req.MsgID] != ""
	go func() {
		defer cancel()
		ans := nntp.Wait(ctx, up.Submit(ctx, req))
		r.mu.Lock()
		if r.readings[req.MsgID] == rd {
			delete(r.readings, req.MsgID)
		}
		if ans.Present() && ans.Body != nil {
			switch {
			case r.first[req.MsgID]:
				r.held[req.MsgID] = ans.Body
			case !owned && r.owner[req.MsgID] == "":
				r.keepLooseLocked(req.MsgID, ans.Body)
			}
		}
		r.mu.Unlock()
		rd.answer = ans
		close(rd.done)
	}()
	return rd
}

func (r *Registry) leave(msgid string, rd *reading) {
	r.mu.Lock()
	defer r.mu.Unlock()
	if rd.waiters--; rd.waiters > 0 {
		return
	}
	if r.readings[msgid] == rd {
		delete(r.readings, msgid) // given up: the next to ask starts anew
	}
	rd.cancel()
}

// bodyLocked is a piece's body in memory, or nil.
func (r *Registry) bodyLocked(msgid string) []byte {
	if body := r.held[msgid]; body != nil {
		return body
	}
	for _, l := range r.loose {
		if l.msgid == msgid {
			return l.body
		}
	}
	return nil
}

func (r *Registry) keepLooseLocked(msgid string, body []byte) {
	r.loose = append(r.loose, loose{msgid: msgid, body: body, at: time.Now()})
	total := 0
	for _, l := range r.loose {
		total += len(l.body)
	}
	for total > looseMost {
		total -= len(r.loose[0].body)
		r.loose = slices.Delete(r.loose, 0, 1)
	}
	time.AfterFunc(looseFor, func() {
		r.mu.Lock()
		defer r.mu.Unlock()
		r.loose = slices.DeleteFunc(r.loose, func(l loose) bool { return time.Since(l.at) >= looseFor })
	})
}

// takeLooseLocked gives a copy just registered the bodies read of its pieces before.
func (r *Registry) takeLooseLocked(id string) {
	r.loose = slices.DeleteFunc(r.loose, func(l loose) bool {
		if r.owner[l.msgid] != id {
			return false
		}
		if r.first[l.msgid] {
			r.held[l.msgid] = l.body
		}
		return true
	})
}
