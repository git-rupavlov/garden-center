# Architecture and roadmap

Phase 1 vertical slice: simulator -> MQTT -> validated collector -> PostgreSQL -> FastAPI -> browser dashboard.

The database image includes TimescaleDB, but the initial schema uses ordinary PostgreSQL tables. Next: hypertables, retention and migrations. Device discovery is implicit from telemetry. Sensor identity is the combination of site, device, sensor, metric and depth. Next: independent sensor and location registries, heartbeat messages, calibration history, configurable policies, physical topology, React/TypeScript and ECharts, weather integration, data quality and durable correlated issues.

All simulator readings are synthetic; moisture values are not calibrated field observations. The prototype uses a local-only HTTP port and an internal anonymous MQTT broker. Do not expose either service externally without authentication, TLS, access controls and proper secrets. MQTT QoS 1 with database deduplication is not a durable end-to-end delivery guarantee; add persistent buffering and acknowledgement handling before field deployment.
