//! The routes of `control.sock`, each handed to the module that answers it.

use axum::Router;
use axum::http::StatusCode;
use axum::routing::{delete, get, post};

use crate::state::AppState;
use crate::types::ApiError;
use crate::{catalog, config, live, login_test, notices, prepare, stream};

pub fn router(app: AppState) -> Router {
    Router::new()
        .route("/v1/health", get(live::get_health))
        .route("/v1/live", get(live::get_live))
        .route("/v1/notices", get(notices::get_notices))
        .route("/v1/config", post(config::post_config))
        .route("/v1/login-test", post(login_test::post_login_test))
        .route("/v1/prepare", post(prepare::post_prepare))
        .route("/v1/prepared", get(catalog::get_prepared))
        .route("/v1/jobs/{id}", delete(prepare::delete_job))
        .route("/v1/stream/{fileId}", get(stream::get_stream)) // HEAD too
        .route("/v1/cache/clear", post(stream::post_clear))
        .fallback(async || ApiError::new(StatusCode::NOT_FOUND, "not_found", "not found"))
        .method_not_allowed_fallback(async || {
            ApiError::new(
                StatusCode::METHOD_NOT_ALLOWED,
                "method_not_allowed",
                "method not allowed",
            )
        })
        .with_state(app)
}
