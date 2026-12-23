use axum::{
    Router,
    body::{Body, to_bytes},
    http::{Request, StatusCode, header},
};
use serde_json::{Value, json};
use tower::ServiceExt;

pub async fn health_response(app: &Router, expected: StatusCode) -> Value {
    let request = Request::get("/health").body(Body::empty()).unwrap();
    let response = app.clone().oneshot(request).await.unwrap();
    assert_eq!(response.status(), expected);
    let headers = response.headers();
    assert_eq!(headers[header::CONTENT_TYPE], "application/json");
    assert_eq!(headers[header::CACHE_CONTROL], "no-store");

    let bytes = to_bytes(response.into_body(), 4096).await.unwrap();
    let body: Value = serde_json::from_slice(&bytes).unwrap();
    let status = match expected {
        StatusCode::OK => "ok",
        StatusCode::SERVICE_UNAVAILABLE => "unavailable",
        _ => panic!("unexpected status in health contract"),
    };
    assert_eq!(body, json!({ "status": status }));
    body
}
