//! The gate: how many pieces are found before a film is let out.

use std::collections::HashSet;
use std::ops::Range;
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

/// The first pieces of a post that are all asked for.
const OPENING: usize = 100;

/// `count` of the items, spread evenly; all when there are no more than that.
fn evenly(items: &[usize], count: usize) -> Vec<usize> {
    let (n, count) = (items.len(), count.min(items.len()));
    (0..count)
        .map(|i| items[(2 * i + 1) * n / (2 * count)])
        .collect()
}

/// The gates under way: together they ask no more than the connections carry.
#[derive(Default)]
pub struct Running {
    all: AtomicUsize,
    /// Those a viewer waits for: they share with each other only.
    waited_for: AtomicUsize,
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
pub fn aim(parts: &[Range<usize>], threshold: usize, episodes: usize) -> Vec<usize> {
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
    pub running: &'a Running,
    pub config: &'a Config,
    pub who: &'a WhoWaits,
    /// Whether something goes before work nobody waits for: a Prepare a viewer waits for, or a film that plays.
    pub goes_before: &'a (dyn Fn() -> bool + Send + Sync),
    /// The pieces that are there: neither the gate nor a later check asks for them again.
    pub there: Mutex<HashSet<String>>,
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

    /// Asks for `gate_threshold` of the pieces for each episode the post holds, all in one run: no answer is waited for
    /// before the next piece is asked for. Which ones, and in what order: [`aim`]. `parts` says where each file of the
    /// video lies among the pieces. `found` hears of each piece with the count so far. A copy whose pieces are not all
    /// found within `slow_copy_sec` is given up ([`Self::time_is_up`]).
    pub async fn check(
        &self,
        pieces: &[&str],
        parts: &[Range<usize>],
        episodes: usize,
        found: impl FnMut(usize),
    ) -> Result<(), ApiError> {
        let aimed = aim(parts, self.config.settings.gate_threshold, episodes);
        let ids: Vec<&str> = aimed.into_iter().map(|at| pieces[at]).collect();
        tokio::select! {
            biased;
            said = self.ask_each(&ids, found) => said,
            () = self.time_is_up() => Err(ApiError::new(
                StatusCode::GATEWAY_TIMEOUT, "slow", "its pieces were not found in time",
            )),
        }
    }

    /// Asks whether these pieces are there too, which [`Self::check`] does not ask for. They count as a gate of their own,
    /// so that all questions together stay within what the connections carry.
    pub async fn check_also(&self, ids: &[&str]) -> Result<(), ApiError> {
        if ids.is_empty() {
            return Ok(());
        }
        self.ask_each(ids, |_| {}).await
    }

    /// `found` counts those too that are known to be there already.
    async fn ask_each(&self, ids: &[&str], mut found: impl FnMut(usize)) -> Result<(), ApiError> {
        let mut counted = Counted::new(self.running);
        counted.sharing(self.who.lane()); // the others make room from now on
        let share = questions_at_once(self.config);
        let all = ids.len();
        let there = || self.there.lock().unwrap_or_else(PoisonError::into_inner);
        let ids: Vec<&str> = {
            let there = there();
            (ids.iter().copied())
                .filter(|id| !there.contains(*id))
                .collect()
        };
        let mut yes = all - ids.len();
        if yes > 0 {
            found(yes);
        }
        let mut next = ids.into_iter();
        let mut asked = FuturesUnordered::new();
        loop {
            // Looked at for each question: Gates that begin together would else ask for more than their share.
            while asked.len() < (share / counted.sharing(self.who.lane())).max(1) {
                let Some(id) = next.next() else { break };
                asked.push(self.ask(id).map(move |said| (id, said)));
            }
            let said = tokio::select! {
                biased;
                said = asked.next() => said,
                // A press: it may ask for more at once.
                _ = self.who.raised(), if !counted.waited_for => continue,
            };
            match said {
                None => return Ok(()),
                Some((id, Ok(()))) => {
                    there().insert(id.to_owned());
                    yes += 1;
                    found(yes);
                }
                Some((_, Err(mut why))) => {
                    // A 430 that came in the same instant says more than a fault.
                    while let Some(Some((_, other))) = asked.next().now_or_never() {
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
