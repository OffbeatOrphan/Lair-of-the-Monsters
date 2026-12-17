// Package upstream temporary stand-in until the real upstream pool is merged.
package upstream

import (
	"context"
	"errors"
	"log/slog"
	"sync"

	"kaiju/distributor/internal/nntp"
	"kaiju/distributor/internal/settings"
)

type Pool struct {
	mu   sync.Mutex
	plan int
}

func New(log *slog.Logger) *Pool { return &Pool{} }

func (p *Pool) Configure(pr nntp.Provider, plan int, s settings.Settings) {
	p.mu.Lock()
	p.plan = plan
	p.mu.Unlock()
}

func (p *Pool) LoginTest(ctx context.Context, pr nntp.Provider) (int, error) {
	return 0, errors.New("upstream stub")
}

func (p *Pool) Submit(ctx context.Context, r nntp.Request) *nntp.Pending {
	pending := nntp.NewPending()
	pending.Resolve(nntp.Answer{Reason: "closed"})
	return pending
}

func (p *Pool) Status() nntp.PoolStatus {
	p.mu.Lock()
	defer p.mu.Unlock()
	return nntp.PoolStatus{Plan: p.plan}
}

func (p *Pool) Close() {}
