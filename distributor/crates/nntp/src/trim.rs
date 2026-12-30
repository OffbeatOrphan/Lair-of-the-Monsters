//! Codename: Kaiju's own file (VENDORED.md): how many connections stay open, and who may open more. A provider's plan is
//! one pot for all, so what a Prepare opened for itself and no longer needs is given back.

use std::sync::atomic::Ordering;

use crate::pool::Pool;

/// So many connections playback opens by itself, all films together: enough for any film's speed, and it leaves the rest of
/// a big plan to whoever comes next.
pub const PLAYBACK_MOST: usize = 25;

/// Splits `most` over providers with these plans, by their size, with never more in total. Each gets one while there are
/// enough, and none gets more than its plan.
pub(crate) fn shares(plans: &[usize], most: usize) -> Vec<usize> {
    let total: usize = plans.iter().sum();
    let most = most.min(total);
    let each = usize::from(most >= plans.len());
    let (rest, weights) = (most - each * plans.len(), total - each * plans.len());
    let mut before = 0;
    plans
        .iter()
        .map(|plan| {
            // Rounding each sum, not each share, loses nothing and adds nothing.
            let upto = |sum: usize| (rest * sum).checked_div(weights).unwrap_or(0);
            let from = upto(before);
            before += plan - each;
            each + upto(before) - from
        })
        .collect()
}

impl Pool {
    /// Closes connections without work until `keep` are open, those in doubt first; says how many are still too many.
    /// Work is given out under the same lock, so none of these can get any. Each says goodbye by itself, and its place
    /// counts as taken until that is over.
    pub(crate) fn let_go_of_spare(&self, keep: usize) -> usize {
        let mut state = self.lock();
        let mut over = (state.live() + state.connecting).saturating_sub(keep);
        for doubted in [true, false] {
            let mut at = state.workers.len();
            // From the end, for work goes to the first one that has none.
            while over > 0 && at > 0 {
                at -= 1;
                let worker = &state.workers[at];
                if worker.is_open()
                    && worker.link.is_doubted() == doubted
                    && worker.load.load(Ordering::Relaxed) == 0
                {
                    drop(state.workers.remove(at));
                    over -= 1;
                }
            }
        }
        over
    }
}
