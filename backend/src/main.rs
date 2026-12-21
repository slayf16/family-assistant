use std::{env, process::ExitCode};

use family_backend::{Config, pool, router};
use tokio::net::TcpListener;

const LISTEN_ADDRESS: &str = "0.0.0.0:8080";

#[tokio::main]
async fn main() -> ExitCode {
    if let Err(message) = run().await {
        eprintln!("{message}");
        ExitCode::FAILURE
    } else {
        ExitCode::SUCCESS
    }
}

async fn run() -> Result<(), String> {
    let config = Config::from_lookup(|name| env::var(name).ok())
        .map_err(|name| format!("Missing or empty database setting {name}"))?;
    let listener = TcpListener::bind(LISTEN_ADDRESS)
        .await
        .map_err(|error| format!("Failed to listen on {LISTEN_ADDRESS} ({})", error.kind()))?;
    let connections = pool(&config);
    let app = router(move || {
        let connections = connections.clone();
        async move {
            sqlx::query_scalar::<_, i32>("SELECT 1")
                .fetch_one(&connections)
                .await
                .map(|_| ())
        }
    });

    axum::serve(listener, app)
        .await
        .map_err(|error| format!("HTTP server failed ({})", error.kind()))
}
