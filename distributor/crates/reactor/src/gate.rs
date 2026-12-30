//! The gate: how many pieces are found before a film is let out.

use std::ops::Range;
use std::sync::atomic::{AtomicUsize, Ordering::Relaxed};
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

/// The first pieces of a post that are all asked for.
const OPENING: usize = 100;

/// `count` of the items, spread evenly; all when there are no more than that.
fn evenly(items: &[usize], count: usize) -> Vec<usize> {
    let (n, count) = (items.len(), count.min(items.len()));
    (0..count)
        .map(|i| items[(2 * i + 1) * n / (2 * count)])
        .collect()
}

/// The same items in an order that reaches everywhere from the start: every 2nd comes before those between, every 4th
/// before those, and so on.
fn scattered(items: &[usize]) -> impl Iterator<Item = usize> {
    let mut order: Vec<usize> = (0..items.len()).collect();
    order.sort_unstable_by_key(|i| i.reverse_bits());
    order.into_iter().map(|i| items[i])
}

/// The places of the pieces to ask for, `threshold` for each episode and none twice, in the order of asking: the opening,
/// the very end, one of every part, and the rest spread evenly. `parts`: where each file of the video lies among the
/// pieces, one after the other.
fn aim(parts: &[Range<usize>], threshold: usize, episodes: usize) -> Vec<usize> {
    let pieces = parts.last().map_or(0, |last| last.end);
    let count = threshold.saturating_mul(episodes).min(pieces);
    if count == 0 {
        return Vec::new();
    }
    let end = pieces - 1;
    // The end is the last part's piece, the opening that of the parts it reaches. A part's first piece holds its header.
    let starts: Vec<usize> = parts
        .iter()
        .filter(|part| !part.is_empty() && part.end <= end)
        .map(|part| part.start)
        .collect();
    let beyond = |opening: usize| &starts[starts.partition_point(|start| *start < opening)..];
    // A piece of every part comes before a full opening. With more parts than pieces some are left out anyway.
    let opening = if starts.len() < count {
        let fits = |opening: &usize| {
            opening + beyond(*opening).len() + usize::from(*opening <= end) <= count
        };
        (0..=OPENING.min(pieces)).rev().find(fits).unwrap_or(0)
    } else {
        OPENING.min(count - 1)
    };
    let mut aimed: Vec<usize> = (0..opening).collect();
    if opening <= end {
        aimed.push(end);
    }
    aimed.extend(scattered(&evenly(beyond(opening), count - aimed.len())));

    let mut chosen = vec![false; pieces];
    for at in &aimed {
        chosen[*at] = true;
    }
    // Where an episode begins is not known: each has an equal stretch of the post, and the same share of the pieces.
    let episodes = episodes.min(pieces);
    let share = |of: usize, episode: usize| of * episode / episodes;
    let mut rest = Vec::new();
    for episode in 0..episodes {
        let stretch = share(pieces, episode)..share(pieces, episode + 1);
        let its = share(count, episode + 1) - share(count, episode);
        let free: Vec<usize> = stretch.clone().filter(|at| !chosen[*at]).collect();
        let had = stretch.len() - free.len();
        rest.extend(evenly(&free, its.saturating_sub(had)));
    }
    // Less is left when a stretch has more parts than its share.
    let rest = evenly(&rest, count - aimed.len());
    aimed.extend(scattered(&rest));
    aimed
}

pub struct Gate<'a> {
    pub usenet: &'a Usenet,
    /// The gates under way: together they ask no more than the connections carry.
    pub running: &'a AtomicUsize,
    pub config: &'a Config,
    pub lane: Lane,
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
    /// before the next piece is asked for. `parts` says where each file of the video lies among the pieces. `found` hears
    /// of each piece with the count so far. Who waits gives up a copy whose pieces are not all found within
    /// `slow_copy_sec`.
    pub async fn check(
        &self,
        pieces: &[&str],
        parts: &[Range<usize>],
        episodes: usize,
        mut found: impl FnMut(usize),
    ) -> Result<(), ApiError> {
        let set = &self.config.settings;
        self.running.fetch_add(1, Relaxed);
        let _counted = Counted(self.running);
        let share = questions_at_once(self.config);
        let mut next = aim(parts, set.gate_threshold, episodes).into_iter();
        let mut asked = FuturesUnordered::new();
        let mut yes = 0;
        let slow = tokio::time::sleep(Duration::from_secs_f64(set.slow_copy_sec));
        tokio::pin!(slow);
        loop {
            while asked.len() < (share / self.running.load(Relaxed).max(1)).max(1) {
                let Some(at) = next.next() else { break };
                asked.push(self.ask(pieces[at]));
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
