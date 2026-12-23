//! Turns an NZB into a file that can be streamed. Not built yet.

use axum::extract::{Path, Request, State};
use axum::response::{IntoResponse, Response};

use crate::state::{AppState, Dirs};
use crate::types::{ApiError, Config};

/// The jobs under way, and what the gate keeps.
pub struct Prepares;

impl Prepares {
    #[must_use]
    pub const fn new(_dirs: &Dirs) -> Self {
        Self
    }

    /// A new config was taken.
    #[allow(clippy::unused_async, reason = "not built yet")]
    pub async fn configure(&self, _config: &Config) {}
}

/// `POST /v1/prepare`: read its body with `read_json` and `MAX_PREPARE_BODY_BYTES`.
pub async fn post_prepare(State(_app): State<AppState>, _request: Request) -> Response {
    ApiError::not_built().into_response()
}

/// `DELETE /v1/jobs/{id}`
pub async fn delete_job(State(_app): State<AppState>, Path(_id): Path<String>) -> Response {
    ApiError::not_built().into_response()
}
