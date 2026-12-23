//! `POST /v1/login-test`: tries a provider's login, saved or not.

use axum::Json;
use axum::extract::{Request, State};
use infinidysk_nntp::{Connection, Error};

use crate::config::{check_login, endpoint};
use crate::state::AppState;
use crate::types::{ApiError, LoginTest, MAX_BODY_BYTES, ProviderLogin, read_json};

pub async fn post_login_test(
    State(app): State<AppState>,
    request: Request,
) -> Result<Json<LoginTest>, ApiError> {
    let login: ProviderLogin = read_json(request, MAX_BODY_BYTES).await?;
    check_login(&login).map_err(ApiError::bad_request)?;
    // With every connection of the plan open on this very login, one more would be refused: those prove it works.
    let full =
        app.config().providers.iter().any(|p| {
            p.login == login
                && app.usenet.client().stats().iter().any(|s| {
                    s.key == p.id && s.connect_error.is_none() && s.live >= s.max_connections
                })
        });
    let tried = if full {
        Ok(())
    } else {
        match endpoint(&login) {
            Ok(endpoint) => match Connection::connect(&endpoint).await {
                Ok(connection) => {
                    connection.quit().await;
                    Ok(())
                }
                Err(error) => Err(error),
            },
            Err(error) => Err(error),
        }
    };
    Ok(Json(match tried {
        Ok(()) => LoginTest {
            ok: true,
            code: None,
            message: None,
        },
        Err(error) => LoginTest {
            ok: false,
            code: code(&error),
            message: Some(hide(error.connect_problem(), &login)),
        },
    }))
}

const fn code(error: &Error) -> Option<u16> {
    match error {
        Error::AuthRejected { code, .. }
        | Error::ConnectionLimit { code, .. }
        | Error::Status { code, .. } => Some(*code),
        _ => None,
    }
}

/// A server's refusal can repeat the login it was sent.
pub(crate) fn hide(mut text: String, login: &ProviderLogin) -> String {
    let mut secrets = [&login.password, &login.username, &login.host];
    secrets.sort_by_key(|s| std::cmp::Reverse(s.len()));
    for secret in secrets {
        if secret.trim().len() >= 3 {
            text = text.replace(secret.trim(), "[redacted]");
        }
    }
    text
}
