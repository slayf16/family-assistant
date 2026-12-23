use std::time::Duration;

use axum::{
    Json, Router,
    http::{StatusCode, header},
    routing::get,
};
use serde_json::json;
use sqlx::{
    PgPool,
    postgres::{PgConnectOptions, PgPoolOptions},
};
use tokio::time::timeout;

const DATABASE_CHECK_BUDGET: Duration = Duration::from_secs(2);

pub fn router<F, Fut, E>(check: F) -> Router
where
    F: Fn() -> Fut + Clone + Send + Sync + 'static,
    Fut: Future<Output = Result<(), E>> + Send + 'static,
    E: Send + 'static,
{
    Router::new().route(
        "/health",
        get(move || {
            let check = check.clone();
            async move {
                let (code, status) = match timeout(DATABASE_CHECK_BUDGET, check()).await {
                    Ok(Ok(())) => (StatusCode::OK, "ok"),
                    _ => (StatusCode::SERVICE_UNAVAILABLE, "unavailable"),
                };
                (
                    code,
                    [(header::CACHE_CONTROL, "no-store")],
                    Json(json!({ "status": status })),
                )
            }
        }),
    )
}

pub struct Config {
    database: String,
    username: String,
    password: String,
}

impl Config {
    pub fn from_lookup(read: impl Fn(&str) -> Option<String>) -> Result<Self, &'static str> {
        let required = |name| read(name).filter(|value| !value.is_empty()).ok_or(name);
        Ok(Self {
            database: required("POSTGRES_DB")?,
            username: required("POSTGRES_USER")?,
            password: required("POSTGRES_PASSWORD")?,
        })
    }
}

pub fn pool(config: &Config) -> PgPool {
    let options = PgConnectOptions::new_without_pgpass()
        .host("postgres")
        .port(5432)
        .database(&config.database)
        .username(&config.username)
        .password(&config.password);
    PgPoolOptions::new()
        .min_connections(0)
        .max_connections(5)
        .connect_lazy_with(options)
}
