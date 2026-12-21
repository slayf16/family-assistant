use family_backend::{Config, pool};

const PASSWORD: &str = "test-marker@:/?#%";

fn example(key: &str) -> Option<String> {
    match key {
        "POSTGRES_DB" => Some("family_assistant_dev".into()),
        "POSTGRES_USER" => Some("family_dev".into()),
        "POSTGRES_PASSWORD" => Some(PASSWORD.into()),
        _ => None,
    }
}

// AC-07. The host HTTPS port belongs to Compose, not the database client.
#[test]
fn accepts_complete_database_settings() {
    assert!(Config::from_lookup(example).is_ok());
}

#[test]
fn missing_and_empty_database_settings_are_rejected_safely() {
    for name in ["POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD"] {
        for invalid in [None, Some(String::new())] {
            let config = Config::from_lookup(|key| {
                if key == name {
                    invalid.clone()
                } else {
                    example(key)
                }
            });
            let Err(error) = config else {
                panic!("expected rejection of missing or empty {name}");
            };
            let message = error.to_string();
            assert!(message.contains(name), "error should identify {name}");
            assert!(!message.contains(PASSWORD));
            assert!(!message.contains("postgres://"));
            assert!(!message.contains("postgresql://"));
        }
    }
}

// AC-05. Inspect the same SQLx pool that the server constructs at startup.
#[tokio::test]
async fn database_pool_starts_lazy_and_caps_connections_at_five() {
    let settings = Config::from_lookup(example).expect("valid database settings");
    let connections = pool(&settings);
    assert_eq!(connections.options().get_min_connections(), 0);
    assert_eq!(connections.options().get_max_connections(), 5);
    assert_eq!(connections.size(), 0);
}
