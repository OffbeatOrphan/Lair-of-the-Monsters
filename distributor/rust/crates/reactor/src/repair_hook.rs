//! Where repaired articles come from. Nothing is repaired today: [`NoopRepair`].

use std::sync::Arc;

use infinidysk_nntp::{ArticleFuture, Body, RepairKey};

pub trait RepairLookup: Send + Sync {
    /// `None` at once when there is no repair for the article: the provider is asked.
    fn lookup<'a>(&'a self, key: RepairKey<'a>) -> Option<ArticleFuture<'a, Option<Body>>>;
}

pub struct NoopRepair;

impl RepairLookup for NoopRepair {
    fn lookup<'a>(&'a self, _key: RepairKey<'a>) -> Option<ArticleFuture<'a, Option<Body>>> {
        None
    }
}

/// The lookup as the shared client asks it, below every reader.
pub fn for_client(repairs: Arc<dyn RepairLookup>) -> infinidysk_nntp::RepairLookup {
    Box::new(move |key| {
        // The future may outlive this borrow of `repairs`, so it owns a handle and what it asks for.
        drop(repairs.lookup(key)?);
        let repairs = Arc::clone(&repairs);
        Some(Box::pin(async move {
            match repairs.lookup(key) {
                Some(found) => found.await,
                None => Ok(None),
            }
        }))
    })
}
