//! The gate: how many pieces are found before a film is let out.

use std::sync::atomic::{AtomicUsize, Ordering::Relaxed};
use std::sync::{Mutex, PoisonError};
use std::time::Duration;

use axum::http::StatusCode;
use futures_util::stream::FuturesUnordered;
use futures_util::{FutureExt, StreamExt};
use infinidysk_nntp::Error;

use crate::types::{ApiError, Config, Lane};
use crate::usenet::Usenet;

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

pub struct Gate<'a> {
    pub usenet: &'a Usenet,
    /// The gates under way: together they ask no more than the connections carry.
    pub running: &'a AtomicUsize,
    pub config: &'a Config,
    pub lane: Lane,
    /// The pieces it asked for. An open gate found every one of them.
    pub asked: Mutex<Vec<String>>,
}

struct Counted<'a>(&'a AtomicUsize);

impl Drop for Counted<'_> {
    fn drop(&mut self) {
        self.0.fetch_sub(1, Relaxed);
    }
}

impl Gate<'_> {
    /// Asked again on another connection when late: the first yes or 430 wins. Only for who waits: another lane's request
    /// is late because it stands in line.
    async fn ask(&self, id: &str) -> Result<(), Error> {
        let asked = &self.asked;
        asked
            .lock()
            .unwrap_or_else(PoisonError::into_inner)
            .push(id.to_owned());
        let first = self.usenet.stat(self.lane, id);
        if self.lane != Lane::Blocking {
            return first.await;
        }
        tokio::pin!(first);
        let late = Duration::from_secs_f64(self.config.settings.retry_late_sec);
        if let Ok(said) = tokio::time::timeout(late, &mut first).await {
            return said;
        }
        let again = self.usenet.stat(self.lane, id);
        tokio::pin!(again);
        let sure = |said: &Result<(), Error>| matches!(said, Ok(()) | Err(Error::NotFound));
        tokio::select! {
            said = &mut first => if sure(&said) { said } else { again.await },
            said = &mut again => if sure(&said) { said } else { first.await },
        }
    }

    /// Asks for `gate_threshold` of the pieces for each episode the post holds, all in one run: no answer is waited for
    /// before the next piece is asked for. `found` hears of each piece with the count so far. Who waits gives up a copy
    /// whose pieces are not all found within `slow_copy_sec`.
    pub async fn check(
        &self,
        pieces: &[&str],
        episodes: usize,
        mut found: impl FnMut(usize),
    ) -> Result<(), ApiError> {
        let set = &self.config.settings;
        self.running.fetch_add(1, Relaxed);
        let _counted = Counted(self.running);
        let share = questions_at_once(self.config);
        let mut next = pick_sample(pieces, set.gate_threshold.saturating_mul(episodes)).into_iter();
        let mut asked = FuturesUnordered::new();
        let mut yes = 0;
        let slow = tokio::time::sleep(Duration::from_secs_f64(set.slow_copy_sec));
        tokio::pin!(slow);
        loop {
            while asked.len() < (share / self.running.load(Relaxed).max(1)).max(1) {
                let Some(id) = next.next() else { break };
                asked.push(self.ask(id));
            }
            let said = tokio::select! {
                biased;
                said = asked.next() => said,
                () = &mut slow, if self.lane == Lane::Blocking => return Err(ApiError::new(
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
