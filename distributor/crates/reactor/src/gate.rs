//! The gate: how many pieces are found before a film is let out.

use std::sync::atomic::{AtomicUsize, Ordering::Relaxed};
use std::sync::{Mutex, PoisonError};
use std::time::Duration;

use axum::http::StatusCode;
use futures_util::stream::FuturesUnordered;
use futures_util::{FutureExt, StreamExt};
use infinidysk_nntp::{Demand, Error};
use tokio::time::Instant;

use crate::types::{ApiError, Config, Lane};
use crate::usenet::Usenet;
use crate::who_waits::WhoWaits;

/// Fewer than this are never asked at once, however small the plan.
const LEAST_AT_ONCE: usize = 4;

/// Only a 430 of every provider condemns a Source. All else says nothing about it.
pub fn refusal(error: &Error) -> ApiError {
    if matches!(error, Error::NotFound) {
        return ApiError::bad_source(
            StatusCode::UNPROCESSABLE_ENTITY,
            "missing_articles",
            "an article of it is on no provider",
        );
    }
    ApiError::new(
        StatusCode::SERVICE_UNAVAILABLE,
        "provider_unavailable",
        "no provider gave an answer that can be used",
    )
}

fn on_all_connections(config: &Config, each: usize) -> usize {
    let connections: usize = config.providers.iter().map(|p| p.connections).sum();
    (connections * each).max(LEAST_AT_ONCE)
}

/// The most downloads one job may have under way.
pub fn at_once(config: &Config) -> usize {
    on_all_connections(config, config.settings.piece_inflight)
}

/// The most existence questions all gates together may have under way.
fn questions_at_once(config: &Config) -> usize {
    on_all_connections(config, config.settings.stat_inflight)
}

/// `count` of the pieces spread evenly, the first and the last among them; all when there are no more than that.
pub fn pick_sample<T: Clone>(pieces: &[T], count: usize) -> Vec<T> {
    let n = pieces.len();
    if count >= n || count < 2 {
        return pieces.to_vec();
    }
    let gaps = count - 1;
    (0..count)
        .map(|i| pieces[(2 * i * (n - 1) + gaps) / (2 * gaps)].clone())
        .collect()
}

/// The gates under way: together they ask no more than the connections carry.
#[derive(Default)]
pub struct Running {
    all: AtomicUsize,
    /// Those a viewer waits for: they share with each other only.
    waited_for: AtomicUsize,
}

/// The same pieces, each once, in an order in which any few that follow each other lie spread over the whole post: steps
/// of about 0.618 of its length, round and round. So a part that is missing, as the end of an upload that broke off, is
/// come upon early.
fn spread<T: Clone>(pieces: &[T]) -> Vec<T> {
    let n = pieces.len();
    let mut step = (n * 618 / 1000).max(1);
    // Without a common divisor the steps reach every piece.
    while common_divisor(step, n) > 1 {
        step += 1;
    }
    (0..n).map(|i| pieces[i * step % n].clone()).collect()
}

fn common_divisor(a: usize, b: usize) -> usize {
    if b == 0 { a } else { common_divisor(b, a % b) }
}

pub struct Gate<'a> {
    pub usenet: &'a Usenet,
    pub running: &'a Running,
    pub config: &'a Config,
    pub who: &'a WhoWaits,
    /// Whether something goes before work nobody waits for: a Prepare a viewer waits for, or a film that plays.
    pub goes_before: &'a (dyn Fn() -> bool + Send + Sync),
    /// The pieces it asked for. An open gate found every one of them.
    pub asked: Mutex<Vec<String>>,
}

struct Counted<'a> {
    running: &'a Running,
    waited_for: bool,
}

impl<'a> Counted<'a> {
    fn new(running: &'a Running) -> Self {
        running.all.fetch_add(1, Relaxed);
        Self {
            running,
            waited_for: false,
        }
    }

    /// The gates this one shares its questions with, itself among them.
    fn sharing(&mut self, lane: Lane) -> usize {
        if lane != Lane::Blocking {
            return self.running.all.load(Relaxed).max(1);
        }
        if !self.waited_for {
            self.waited_for = true;
            self.running.waited_for.fetch_add(1, Relaxed);
        }
        self.running.waited_for.load(Relaxed).max(1)
    }
}

impl Drop for Counted<'_> {
    fn drop(&mut self) {
        self.running.all.fetch_sub(1, Relaxed);
        if self.waited_for {
            self.running.waited_for.fetch_sub(1, Relaxed);
        }
    }
}

impl Gate<'_> {
    /// Asked again on another connection when the answer is late, counted from when it was sent: a request nobody waits for
    /// may stand in line long before that. The first yes or 430 wins.
    async fn ask(&self, id: &str) -> Result<(), Error> {
        self.asked
            .lock()
            .unwrap_or_else(PoisonError::into_inner)
            .push(id.to_owned());
        let sent = Demand::read_ahead();
        let first = self.usenet.prepare_stat(self.who, id, &sent);
        if self.who.lane() == Lane::ReadAhead {
            return first.await;
        }
        tokio::pin!(first);
        let late = async {
            sent.wait_connected().await;
            tokio::time::sleep(Duration::from_secs_f64(self.config.settings.retry_late_sec)).await;
        };
        tokio::select! {
            biased;
            said = &mut first => return said,
            () = late => {}
        }
        let sent_again = Demand::read_ahead();
        let again = self.usenet.prepare_stat(self.who, id, &sent_again);
        tokio::pin!(again);
        let sure = |said: &Result<(), Error>| matches!(said, Ok(()) | Err(Error::NotFound));
        tokio::select! {
            said = &mut first => if sure(&said) { said } else { again.await },
            said = &mut again => if sure(&said) { said } else { first.await },
        }
    }

    /// Comes when the pieces should all have been found. A viewer waits `slow_copy_sec`, for a copy under way counted from
    /// the press. Work nobody waits for has as long, but its clock stands still while something goes before it.
    async fn time_is_up(&self) {
        /// How often it is looked at whether something goes before it.
        const LOOK: Duration = Duration::from_millis(50);
        let began = Instant::now();
        let time = Duration::from_secs_f64(self.config.settings.slow_copy_sec);
        let unwaited = async {
            if self.who.lane() == Lane::ReadAhead {
                return std::future::pending().await;
            }
            let mut left = time;
            while !left.is_zero() {
                let since = Instant::now();
                let stood = (self.goes_before)();
                tokio::time::sleep(left.min(LOOK)).await;
                if !stood && !(self.goes_before)() {
                    left = left.saturating_sub(since.elapsed());
                }
            }
        };
        let since = tokio::select! {
            biased;
            since = self.who.raised() => since,
            () = unwaited => return,
        };
        tokio::time::sleep_until(since.max(began) + time).await;
    }

    /// Asks for `gate_threshold` of the pieces for each episode the post holds, all in one run, in an order spread over the
    /// post: no answer is waited for
    /// before the next piece is asked for. `found` hears of each piece with the count so far. A copy whose pieces are not
    /// all found within `slow_copy_sec` is given up ([`Self::time_is_up`]).
    pub async fn check(
        &self,
        pieces: &[&str],
        episodes: usize,
        mut found: impl FnMut(usize),
    ) -> Result<(), ApiError> {
        let set = &self.config.settings;
        let mut counted = Counted::new(self.running);
        counted.sharing(self.who.lane()); // the others make room from now on
        let sample = pick_sample(pieces, set.gate_threshold.saturating_mul(episodes));
        let mut next = spread(&sample).into_iter();
        let share = questions_at_once(self.config);
        let mut asked = FuturesUnordered::new();
        let mut yes = 0;
        let slow = self.time_is_up();
        tokio::pin!(slow);
        loop {
            // Looked at for each question: Gates that begin together would else ask for more than their share.
            while asked.len() < (share / counted.sharing(self.who.lane())).max(1) {
                let Some(id) = next.next() else { break };
                asked.push(self.ask(id));
            }
            let said = tokio::select! {
                biased;
                said = asked.next() => said,
                // A press: it may ask for more at once.
                _ = self.who.raised(), if !counted.waited_for => continue,
                () = &mut slow => return Err(ApiError::new(
                    StatusCode::GATEWAY_TIMEOUT, "slow", "its pieces were not found in time",
                )),
            };
            match said {
                None => return Ok(()),
                Some(Ok(())) => {
                    yes += 1;
                    found(yes);
                }
                Some(Err(mut why)) => {
                    // A 430 that came in the same instant says more than a fault.
                    while let Some(Some(other)) = asked.next().now_or_never() {
                        if let Err(e @ Error::NotFound) = other {
                            why = e;
                        }
                    }
                    return Err(refusal(&why));
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::spread;

    #[test]
    fn a_spread_order_has_every_piece_once() {
        for n in [0, 1, 2, 3, 4, 10, 618, 750, 1000, 7500] {
            let pieces: Vec<usize> = (0..n).collect();
            let mut order = spread(&pieces);
            order.sort_unstable();
            assert_eq!(order, pieces, "{n}");
        }
    }
}
