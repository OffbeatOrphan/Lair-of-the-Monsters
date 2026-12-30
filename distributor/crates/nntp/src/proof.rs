//! Codename: Kaiju's own file (VENDORED.md): whether a connection that had no work is still alive. One that died without
//! a sign looks as healthy as any other, and what was asked of it waited 10 s. So it is asked the time (DATE), which a
//! provider answers at once however slow its articles are: before the first request after a pause, in the same packet, and
//! now and then while it has no work. No answer means that it is dead, and what was asked of it goes to another one.

use std::sync::atomic::Ordering;
use std::time::Duration;

use infinidysk_core::wait::now_ns;

use crate::Error;
use crate::pool::{State, WorkerRun};

/// Without work for this long, a connection is asked before it is trusted again.
pub(crate) const UNPROVEN: Duration = Duration::from_millis(500);
/// How often a connection without work is asked.
pub(crate) const CHECK_EVERY: Duration = Duration::from_secs(10);
/// The shortest wait for the answer; a far provider gets longer (`Connection::proof_wait`).
pub(crate) const WAIT: Duration = Duration::from_millis(500);
/// The longest wait: while other connections are being sent something, a full line may only make the answer late.
pub(crate) const LONG_WAIT: Duration = Duration::from_secs(2);
const LOOK_AGAIN: Duration = Duration::from_millis(50);
/// Two questions this close together were asked at the same time.
const TOGETHER: u64 = 100_000_000;
/// A new connection that took longer than this after the first death means that nothing got through meanwhile.
const LINE_AWAY: Duration = Duration::from_secs(3);

/// What a pool knows of its connections' lives.
#[derive(Debug, Default)]
pub(crate) struct Proofs {
    /// When the newest question that got an answer was asked.
    answered: u64,
    /// Connections that died and are not in the log yet, and when the first of them was asked.
    died: usize,
    first: u64,
    /// The connections there were before they died, until they are replaced.
    before: usize,
}

impl Proofs {
    /// Something asked at `asked` was answered, by an old connection or a new one: the line is whole. Says in the log
    /// what died before it.
    pub(crate) fn answered(&mut self, asked: u64, host: &str) {
        self.answered = self.answered.max(asked);
        if self.died == 0 || asked + TOGETHER < self.first {
            return;
        }
        let connections = std::mem::take(&mut self.died);
        let after = Duration::from_nanos(now_ns().saturating_sub(self.first));
        let after_ms = after.as_millis();
        if after < LINE_AWAY {
            tracing::info!(
                host,
                connections,
                after_ms,
                "idle provider connections had died; the line itself is whole, for another connection answers"
            );
        } else {
            tracing::warn!(
                host,
                connections,
                after_ms,
                "provider connections stopped answering and no other one answered until now: the whole line was away"
            );
        }
    }

    /// No new connection can be made either.
    pub(crate) fn unreachable(&mut self, host: &str) {
        let connections = std::mem::take(&mut self.died);
        if connections > 0 {
            tracing::warn!(
                host,
                connections,
                "provider connections stopped answering and a new one cannot be made: the whole line or the provider is away"
            );
        }
    }

    /// How many connections there were before some died; asked once.
    pub(crate) fn take_before(&mut self) -> usize {
        std::mem::take(&mut self.before)
    }
}

impl State {
    /// Whether connection `id`, silent since it was asked at `asked`, is dead and not only late.
    fn is_dead(&self, id: u32, asked: u64) -> bool {
        self.proofs.answered + TOGETHER >= asked
            || !self
                .workers
                .iter()
                .any(|w| w.link.id != id && w.link.last_byte() > asked)
    }

    /// Connection `id` is dead: it gets no more work, and every other one that was without work as long is asked now.
    fn found_dead(&mut self, id: u32, asked: u64) {
        if self.proofs.died == 0 {
            self.proofs.first = asked;
        }
        self.proofs.died += 1;
        self.proofs.before = self.proofs.before.max(self.slots);
        self.workers.retain(|w| w.link.id != id);
        // The provider may count it a while longer: its refusal then pauses nobody.
        self.begin_recovery(1, crate::sim::Instant::now());
        // One that was heard shortly before that question is as good as new.
        let unproven = UNPROVEN + Duration::from_nanos(now_ns().saturating_sub(asked));
        for w in &self.workers {
            if w.load.load(Ordering::Relaxed) == 0 && w.link.idle_for() >= unproven {
                w.link.doubt();
            }
        }
    }
}

/// Waits for the answer to the question sent at `asked`. [`Error::Timeout`]: the connection is dead, and the pool knows.
pub(crate) async fn prove(run: &mut WorkerRun, asked: u64) -> Result<(), Error> {
    run.conn.pay().await;
    let link = std::sync::Arc::clone(run.conn.link());
    let wait = run.conn.proof_wait();
    let started = tokio::time::Instant::now();
    let mut look = started + wait;
    let answer = {
        let mut read = std::pin::pin!(run.conn.read_proof());
        loop {
            if let Ok(answer) = tokio::time::timeout_at(look, &mut read).await {
                break answer;
            }
            if started.elapsed() >= LONG_WAIT.max(wait) || run.slot.lock().is_dead(link.id, asked) {
                break Err(Error::Timeout);
            }
            look = tokio::time::Instant::now() + LOOK_AGAIN;
        }
    };
    let mut state = run.slot.lock();
    match &answer {
        Ok(()) => {
            state.proofs.answered(asked, &run.host);
            drop(state);
            link.trust();
            run.slot.wall.stamp(&link.heard);
        }
        Err(Error::Timeout) => state.found_dead(link.id, asked),
        Err(_) => {}
    }
    answer
}
