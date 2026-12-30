//! Codename: Kaiju's own file (VENDORED.md): how much one connection carries at once. A question whether an article is
//! there (STAT) is answered in one line and a download (BODY) is not, so more questions than downloads fit. Both take
//! places of one pot, so who goes first and what is kept free count the same for both.

use std::collections::VecDeque;
use std::sync::Arc;
use std::sync::atomic::{AtomicUsize, Ordering};

use crate::Error;
use crate::pool::{Command, Pool, Request, effective_admission};
use crate::proof::free_places;

/// The places of one connection that carries `downloads` or `questions` at once: the least number both divide.
#[must_use]
pub const fn places(downloads: usize, questions: usize) -> usize {
    let (mut a, mut b) = (downloads, questions);
    while b != 0 {
        (a, b) = (b, a % b);
    }
    match downloads.checked_div(a) {
        Some(times) => times * questions,
        None => 0,
    }
}

/// How many connections of a plan of `plan` work that nobody waits for may use at once: those that may be open, less the
/// one a pool leaves to a player.
#[must_use]
pub const fn background_most(plan: usize) -> usize {
    let (open, reserve) = effective_admission(plan - free_places(plan), 1);
    open - reserve
}

/// What one connection carries at once: so many downloads, or so many questions, or some of both.
#[derive(Clone, Copy, Debug)]
pub(crate) struct Room {
    downloads: usize,
    questions: usize,
}

impl Room {
    pub(crate) const fn new(downloads: usize, questions: usize) -> Self {
        Self {
            downloads,
            questions,
        }
    }

    pub(crate) const fn places(self) -> usize {
        places(self.downloads, self.questions)
    }

    /// The places one request takes, whatever its size.
    pub(crate) const fn cost(self, command: Command) -> usize {
        match command {
            Command::Body => self.places() / self.downloads,
            Command::Stat => self.places() / self.questions,
        }
    }

    /// The most requests of one kind.
    pub(crate) fn most(self) -> usize {
        self.downloads.max(self.questions)
    }

    /// Whether `next` may be sent while the answers to `sent` are still to come.
    pub(crate) fn fits(self, sent: &VecDeque<Request>, next: Command) -> bool {
        let taken: usize = sent.iter().map(|r| self.cost(r.command)).sum();
        taken + self.cost(next) <= self.places()
    }
}

/// The places a request takes on its connection until this is dropped, sent or still in line for it.
pub(crate) struct Taken(Arc<AtomicUsize>, usize);

impl Taken {
    /// None yet.
    pub(crate) fn on(connection: &Arc<AtomicUsize>) -> Self {
        Self(Arc::clone(connection), 0)
    }

    /// Takes `places`, once.
    pub(crate) fn take(&mut self, places: usize) {
        if self.1 == 0 {
            self.0.fetch_add(places, Ordering::Relaxed);
            self.1 = places;
        }
    }
}

impl Drop for Taken {
    fn drop(&mut self) {
        self.0.fetch_sub(self.1, Ordering::Relaxed);
    }
}

impl Pool {
    /// Sends up to `questions` STATs down a connection, where it else sends as many as BODYs. For a new pool, before
    /// anything is asked of it. A budget it shares counts in [`places`], as its own does from now on.
    pub fn with_questions(mut self, questions: usize) -> Result<Self, Error> {
        if questions == 0 {
            return Err(Error::InvalidArgument("pool config"));
        }
        self.room = Room::new(self.pipeline_depth(), questions);
        let (cap, reserve) = effective_admission(self.max_connections(), self.room.places());
        self.admission().update_limits(cap, reserve);
        Ok(self)
    }
}
