//! Sends a prepared file to a player, through the memory and disk caches. Not built yet.

use axum::extract::{Path, Request, State};
use axum::response::{IntoResponse, Response};

use crate::state::{AppState, Dirs};
use crate::types::{ApiError, Config};

/// The caches and the streams under way.
pub struct Streams;

impl Streams {
    #[must_use]
    pub const fn new(_dirs: &Dirs) -> Self {
        Self
    }

    /// A new config was taken: its cache caps and limits hold from now on.
    #[allow(clippy::unused_async, reason = "not built yet")]
    pub async fn configure(&self, _config: &Config) {}
}

/// `GET` and `HEAD /v1/stream/{fileId}`
pub async fn get_stream(
    State(_app): State<AppState>,
    Path(_file_id): Path<String>,
    _request: Request,
) -> Response {
    ApiError::not_built().into_response()
}

/// `POST /v1/cache/clear`
pub async fn post_clear(State(_app): State<AppState>, _request: Request) -> Response {
    ApiError::not_built().into_response()
}
