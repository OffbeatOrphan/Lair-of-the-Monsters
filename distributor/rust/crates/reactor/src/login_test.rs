//! `POST /v1/login-test`: tries a provider's login, saved or not.

use axum::Json;
use axum::extract::{Request, State};
use infinidysk_nntp::Connection;

use crate::config::{check_login, endpoint};
use crate::state::AppState;
use crate::types::{ApiError, LoginTest, MAX_BODY_BYTES, ProviderLogin, read_json};

pub async fn post_login_test(
    State(app): State<AppState>,
    request: Request,
) -> Result<Json<LoginTest>, ApiError> {
    let login: ProviderLogin = read_json(request, MAX_BODY_BYTES).await?;
    check_login(&login).map_err(ApiError::bad_request)?;
    // A saved login is tried by its own pool, so the new connection it makes counts in the plan.
    let saved = app
        .config()
        .providers
        .iter()
        .find(|p| p.login == login)
        .map(|p| p.id.clone());
    if let Some(id) = saved
        && let Some(tried) = app.usenet.client().retry(&id).await
    {
        return Ok(Json(match tried {
            Ok(()) => LoginTest {
                ok: true,
                code: None,
                message: None,
            },
            Err(why) => LoginTest {
                ok: false,
                code: why.code,
                message: Some(hide(why.why.to_string(), &login)),
            },
        }));
    }
    let tried = match endpoint(&login) {
        Ok(endpoint) => match Connection::connect(&endpoint).await {
            Ok(connection) => {
                connection.quit().await;
                Ok(())
            }
            Err(error) => Err(error),
        },
        Err(error) => Err(error),
    };
    Ok(Json(match tried {
        Ok(()) => LoginTest {
            ok: true,
            code: None,
            message: None,
        },
        Err(error) => LoginTest {
            ok: false,
            code: error.reply_code(),
            message: Some(hide(error.connect_problem(), &login)),
        },
    }))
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
