//! The prepared files, kept across restarts. Not built yet: it holds none.

use std::sync::Arc;

use axum::extract::{Query, State};
use axum::response::{IntoResponse, Response};
use serde::Deserialize;

use crate::state::{AppState, Dirs};
use crate::types::{ApiError, CatalogFile};

/// What the streamer asks of the catalog. A test gives it a stand-in (`AppState::with`).
pub trait FileLookup: Send + Sync {
    fn file(&self, file_id: &str) -> Option<Arc<CatalogFile>>;
    /// Forgets every prepared file (`/v1/cache/clear`, scope `all`).
    fn clear(&self);
}

pub struct Catalog;

impl Catalog {
    #[must_use]
    pub const fn new(_dirs: &Dirs) -> Self {
        Self
    }
}

impl FileLookup for Catalog {
    fn file(&self, _file_id: &str) -> Option<Arc<CatalogFile>> {
        None
    }

    fn clear(&self) {}
}

#[derive(Deserialize)]
pub struct PreparedQuery {
    pub key: String,
}

/// `GET /v1/prepared?key=`
pub async fn get_prepared(State(_app): State<AppState>, _query: Query<PreparedQuery>) -> Response {
    ApiError::not_built().into_response()
}
