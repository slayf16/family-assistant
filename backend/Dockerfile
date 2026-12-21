FROM rust:1.94.0-bookworm AS build
WORKDIR /app
COPY Cargo.toml Cargo.lock ./
COPY src/ src/
RUN cargo build --locked --release --bin family-backend

FROM debian:bookworm-slim
COPY --from=build /app/target/release/family-backend /usr/local/bin/family-backend
USER 65532:65532
ENTRYPOINT ["/usr/local/bin/family-backend"]
