package upstream

import (
	"context"
	"fmt"
	"strings"
	"sync/atomic"
	"testing"
	"testing/synctest"
	"time"

	"kaiju/distributor/internal/nntp"
	"kaiju/distributor/internal/settings"
)

// --- connections that go silent ---

// silentOn answers nothing on the connections which says are silent, and all others after 100 ms.
func silentOn(which func(conn int) bool) func(*session, ask) string {
	return func(s *session, a ask) string {
		if which(s.conn) {
			<-s.gone
			return ""
		}
		time.Sleep(100 * time.Millisecond)
		return stock(a)
	}
}

// The first piece asked may be one the provider takes long over: that must not hold up every other.
func TestASilentFirstLoginDoesNotKeepTheOthersWaiting(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		prov := &provider{t: t, reply: silentOn(func(conn int) bool { return conn == 1 })}
		pool := prov.pool(t)
		set := settings.Default()
		set.SilentProvider = 8
		pool.Configure(home, 10, set)
		askAll(pool, 1, "first", nntp.BODY, nntp.Playback, alt)
		time.Sleep(provingLimit)
		askAll(pool, 20, "p", nntp.BODY, nntp.Playback, alt)
		time.Sleep(150 * time.Millisecond)
		if _, _, opened := prov.counts(); opened != 10 {
			t.Errorf("%d connections opened, want the whole plan", opened)
		}
	})
}

// --- connections that refuse to serve ---

func TestALoginThatLeadsNowhereIsTriedAgainWithPauses(t *testing.T) {
	for name, want := range map[string]string{
		"":                                "the login worked, but the provider answers nothing after it",
		"400 Too many connections\r\n":    "too many connections are open on this account",
		"480 Authentication required\r\n": "the provider requires a login",
		"502 no\r\n":                      "the provider refuses this account: the login is wrong, or the account is closed or used up",
	} {
		t.Run(strings.TrimSpace(name), func(t *testing.T) {
			synctest.Test(t, func(t *testing.T) {
				var refuses atomic.Bool
				refuses.Store(true)
				prov := &provider{t: t, reply: func(_ *session, a ask) string {
					if refuses.Load() {
						return name
					}
					time.Sleep(100 * time.Millisecond)
					return stock(a)
				}}
				pool := prov.pool(t)
				pool.Configure(home, 50, settings.Default())
				ctx, stop := context.WithCancel(bg)
				defer stop()
				askAlways(ctx, pool, 40, "film", nntp.BODY, nntp.Playback, alt)
				time.Sleep(time.Minute)
				if _, _, opened := prov.counts(); opened > 10 {
					t.Errorf("%d logins in a minute", opened)
				}
				if got := pool.Status().LoginError; got != want {
					t.Errorf("login error %q, want %q", got, want)
				}
				refuses.Store(false)
				time.Sleep(lastPause + time.Second)
				if st := pool.Status(); st.LoginError != "" {
					t.Errorf("after a good answer: %+v", st)
				}
			})
		})
	}
}

func TestOneLoginIsTriedUntilOneWorks(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		var wrong atomic.Bool
		prov := &provider{t: t, password: func(int) string {
			time.Sleep(100 * time.Millisecond)
			if wrong.Load() {
				return "481 no\r\n"
			}
			return "281 welcome\r\n"
		}, reply: slow(100 * time.Millisecond)}
		pool := prov.pool(t)
		logins := func(when string, after time.Duration, want int) {
			t.Helper()
			_, _, before := prov.counts()
			time.Sleep(after)
			synctest.Wait()
			if _, _, opened := prov.counts(); opened-before != want {
				t.Errorf("%s: %d logins in %v, want %d", when, opened-before, after, want)
			}
		}
		ctx, stop := context.WithCancel(bg)
		defer stop()
		pool.Configure(home, 50, settings.Default())
		askAlways(ctx, pool, 300, "check", nntp.STAT, nntp.Check, kaiju)
		synctest.Wait()
		logins("at the start", 199*time.Millisecond, 0) // the one begun by asking
		logins("once it was answered", 2*time.Millisecond, 49)

		wrong.Store(true)
		other := home
		other.Host = "news2.example"
		pool.Configure(other, 50, settings.Default())
		logins("a wrong password", 10*time.Second, 6)
	})
}

func TestAnAnswerOverTheOldLoginDoesNotVouchForTheNewOne(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		prov := &provider{t: t, reply: slow(100 * time.Millisecond)}
		prov.password = func(conn int) string {
			if conn > 1 {
				return "481 no\r\n"
			}
			return "281 welcome\r\n"
		}
		pool := prov.pool(t)
		pool.Configure(home, 20, settings.Default())
		old := askAll(pool, 1, "old", nntp.BODY, nntp.Playback, alt)
		synctest.Wait()
		other := home
		other.Host = "news2.example"
		pool.Configure(other, 20, settings.Default())
		askAll(pool, 200, "new", nntp.STAT, nntp.Check, kaiju)
		wantGood(t, old...)
		time.Sleep(time.Second)
		if _, _, opened := prov.counts(); opened > 5 {
			t.Errorf("%d logins in a second with a wrong password", opened-1)
		}
	})
}

func TestAConnectionThatServesNothingMoreIsReplaced(t *testing.T) {
	for _, code := range []int{400, 480, 481, 482, 502} {
		synctest.Test(t, func(t *testing.T) {
			refuses := func(s *session) bool { return s.conn == 1 }
			prov := &provider{t: t}
			prov.reply = func(s *session, a ask) string {
				if !strings.HasPrefix(a.id, "hello") && refuses(s) {
					return fmt.Sprintf("%d no\r\n", code)
				}
				return stock(a)
			}
			pool := prov.start(t, 3, settings.Default())
			wantGood(t, askAll(pool, 3, "hello", nntp.BODY, nntp.Playback, alt)...)
			before := len(prov.asked())
			wantGood(t, askAll(pool, 30, "film", nntp.BODY, nntp.Playback, alt)...)
			onBad := 0
			for _, a := range prov.asked()[before:] {
				if a.conn == 1 {
					onBad++
				}
			}
			if onBad == 0 || onBad > settings.Default().PieceInflight {
				t.Errorf("%d: %d pieces went to the connection that refuses, want what it had in its pipeline at first", code, onBad)
			}

			// When every connection says so, the answer is that code after 3 tries, and no piece counts as missing.
			refuses = func(*session) bool { return true }
			a := answerOf(askAll(pool, 1, "nowhere", nntp.BODY, nntp.Playback, alt)[0])
			if a.Code != code || a.Missing() || prov.timesAsked("nowhere-0") != 3 {
				t.Errorf("%+v after %d tries, want %d after 3", a, prov.timesAsked("nowhere-0"), code)
			}
		})
	}
}
