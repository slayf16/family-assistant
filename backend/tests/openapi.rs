mod common;

use std::{fs, path::Path};

use axum::http::StatusCode;
use common::health_response;
use family_backend::router;
use serde_json::{Value, json};

fn contract() -> Value {
    // Cargo runs tests from the current package root, even for a binary cached by another checkout.
    let path = Path::new("../contracts/openapi.yaml");
    let bytes = fs::read(path).expect("read contracts/openapi.yaml");
    serde_yaml_ng::from_slice(&bytes).expect("parse the OpenAPI document")
}

// AC-06. Compare the documented inline schema with the actual response,
// independently of whitespace and property order.
fn documents_response(spec: &Value, code: StatusCode, body: &Value) -> bool {
    let route = &spec["paths"]["/health"]["get"];
    let response = &route["responses"][code.as_str()];
    let schema = &response["content"]["application/json"]["schema"];
    let cache = &response["headers"]["Cache-Control"];

    let expected_schema = json!({
        "type": "object",
        "required": ["status"],
        "additionalProperties": false,
        "properties": {
            "status": { "type": "string", "enum": [body["status"]] }
        }
    });
    let nonempty = |value: &Value| value.as_str().is_some_and(|text| !text.trim().is_empty());

    nonempty(&spec["info"]["title"])
        && route["operationId"] == "getHealth"
        && nonempty(&response["description"])
        && schema == &expected_schema
        && cache["required"] == true
        && cache["schema"] == json!({"type": "string", "enum": ["no-store"]})
}

#[tokio::test]
async fn openapi_describes_both_router_responses() {
    let spec = contract();
    assert_eq!(spec["openapi"], "3.0.3");
    assert_eq!(spec["info"]["version"], "0.1.0");
    assert_eq!(spec["servers"][0]["url"], "https://localhost:8443");
    assert_eq!(spec["paths"].as_object().unwrap().len(), 1);
    let path = &spec["paths"]["/health"];
    let operation = &path["get"];
    assert!(operation.get("requestBody").is_none());
    let security = operation.get("security").unwrap_or(&spec["security"]);
    assert!(security.is_null() || security == &json!([]));
    for level in [path, operation] {
        if let Some(parameters) = level.get("parameters") {
            assert!(
                parameters
                    .as_array()
                    .unwrap()
                    .iter()
                    .all(|p| p["required"] != true)
            );
        }
    }
    for method in ["post", "put", "patch", "delete", "head", "options", "trace"] {
        assert!(path.get(method).is_none(), "unexpected operation: {method}");
    }

    for (outcome, code) in [
        (Ok(()), StatusCode::OK),
        (Err("query rejected"), StatusCode::SERVICE_UNAVAILABLE),
    ] {
        let app = router(move || async move { outcome });
        let body = health_response(&app, code).await;
        assert!(
            documents_response(&spec, code, &body),
            "schema mismatch for {code}"
        );
    }
}

#[tokio::test]
async fn contract_check_catches_path_code_and_schema_drift() {
    let app = router(|| async { Ok::<(), &str>(()) });
    let body = health_response(&app, StatusCode::OK).await;
    let original = contract();
    let matches = |spec: &Value| documents_response(spec, StatusCode::OK, &body);
    assert!(matches(&original));

    let mut changed = original.clone();
    changed["info"].as_object_mut().unwrap().remove("title");
    assert!(!matches(&changed));

    let mut changed = original.clone();
    changed["paths"]["/health"]["get"]["responses"]["200"]
        .as_object_mut()
        .unwrap()
        .remove("description");
    assert!(!matches(&changed));

    let mut changed = original.clone();
    changed["paths"]["/health"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
        ["properties"]["status"]["minLength"] = json!(3);
    assert!(!matches(&changed));

    let mut changed = original.clone();
    let paths = changed["paths"].as_object_mut().unwrap();
    let route = paths.remove("/health").unwrap();
    paths.insert("/other".into(), route);
    assert!(!matches(&changed));

    let mut changed = original.clone();
    let responses = changed["paths"]["/health"]["get"]["responses"]
        .as_object_mut()
        .unwrap();
    let response = responses.remove("200").unwrap();
    responses.insert("201".into(), response);
    assert!(!matches(&changed));

    for (field, invalid) in [
        ("/required", json!([])),
        ("/properties/status/enum", json!(["wrong"])),
    ] {
        let mut changed = original.clone();
        let schema = &mut changed["paths"]["/health"]["get"]["responses"]["200"]["content"]["application/json"]
            ["schema"];
        *schema.pointer_mut(field).unwrap() = invalid;
        assert!(!matches(&changed), "failed to detect drift in {field}");
    }
}
