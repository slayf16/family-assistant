mod common;

use std::{
    sync::{
        Arc,
        atomic::{AtomicBool, AtomicUsize, Ordering},
    },
    time::Duration,
};

use axum::{
    body::Body,
    http::{Request, StatusCode},
};
use common::health_response;
use family_backend::router;
use tokio::{
    sync::Semaphore,
    task::JoinSet,
    time::{Instant, sleep, timeout},
};
use tower::ServiceExt;

const READY: Result<(), &str> = Ok(());
const OFFLINE: Result<(), &str> =
    Err("connection refused: postgresql://mock:secret-marker@database");
const UNAVAILABLE: StatusCode = StatusCode::SERVICE_UNAVAILABLE;

// AC-02
#[tokio::test]
async fn ready_returns_ok() {
    let app = router(|| async { READY });
    health_response(&app, StatusCode::OK).await;
}

// AC-03, AC-04, AC-07
#[tokio::test]
async fn cold_start_outage_and_recovery_recheck_the_database_without_exposing_errors() {
    let online = Arc::new(AtomicBool::new(false));
    let state = online.clone();
    let app = router(move || {
        let available = state.load(Ordering::SeqCst);
        async move { if available { READY } else { OFFLINE } }
    });

    health_response(&app, UNAVAILABLE).await;
    online.store(true, Ordering::SeqCst);
    health_response(&app, StatusCode::OK).await;
    online.store(false, Ordering::SeqCst);
    health_response(&app, UNAVAILABLE).await;
    online.store(true, Ordering::SeqCst);
    health_response(&app, StatusCode::OK).await;
    health_response(&app, StatusCode::OK).await;
}

// AC-03. Both stages fit individually, only the combined cost exceeds two seconds.
#[tokio::test(start_paused = true)]
async fn acquisition_and_query_share_one_two_second_deadline() {
    let app = router(|| async {
        sleep(Duration::from_millis(1200)).await;
        sleep(Duration::from_millis(1200)).await;
        READY
    });
    let started = Instant::now();
    health_response(&app, UNAVAILABLE).await;
    assert_eq!(started.elapsed(), Duration::from_secs(2));
}

#[tokio::test(start_paused = true)]
async fn successful_probe_just_inside_the_deadline_is_accepted() {
    let app = router(|| async {
        sleep(Duration::from_millis(1990)).await;
        READY
    });
    health_response(&app, StatusCode::OK).await;
}

// AC-05. Hold the only fake pool slot across a request, then return it.
#[tokio::test(start_paused = true)]
async fn waiting_for_a_busy_pool_times_out_and_next_request_can_recover() {
    let pool = Arc::new(Semaphore::new(1));
    let busy = pool.acquire().await.unwrap();
    let slots = pool.clone();
    let app = router(move || {
        let slots = slots.clone();
        async move {
            let _slot = slots.acquire().await.unwrap();
            READY
        }
    });
    let started = Instant::now();
    timeout(Duration::from_secs(3), health_response(&app, UNAVAILABLE))
        .await
        .expect("waiting for a pool slot must have a deadline");
    assert_eq!(started.elapsed(), Duration::from_secs(2));
    drop(busy);
    health_response(&app, StatusCode::OK).await;
}

#[tokio::test]
async fn every_sequential_and_concurrent_request_probes_the_database() {
    let calls = Arc::new(AtomicUsize::new(0));
    let counter = calls.clone();
    let app = router(move || {
        let counter = counter.clone();
        async move {
            counter.fetch_add(1, Ordering::SeqCst);
            tokio::task::yield_now().await;
            READY
        }
    });
    for _ in 0..10 {
        health_response(&app, StatusCode::OK).await;
    }
    assert_eq!(calls.load(Ordering::SeqCst), 10);

    let mut tasks = JoinSet::new();
    for _ in 0..10 {
        let app = app.clone();
        tasks.spawn(async move { health_response(&app, StatusCode::OK).await });
    }
    while let Some(result) = tasks.join_next().await {
        result.unwrap();
    }
    assert_eq!(calls.load(Ordering::SeqCst), 20);
}

// AC-06
#[tokio::test]
async fn unknown_path_and_wrong_method_are_distinct() {
    let app = router(|| async { READY });
    for (builder, expected) in [
        (Request::get("/missing"), StatusCode::NOT_FOUND),
        (Request::post("/health"), StatusCode::METHOD_NOT_ALLOWED),
    ] {
        let request = builder.body(Body::empty()).unwrap();
        let response = app.clone().oneshot(request).await.unwrap();
        assert_eq!(response.status(), expected);
    }
}
