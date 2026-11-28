# Run locally

From the repository root:

    podman compose up --build -d
    podman compose logs -f app simulator

Open http://localhost:8080 and http://localhost:8080/docs.
Two demo sites appear as the simulator publishes every 10 seconds. History accumulates after startup. Stop the simulator to test offline and stale alerts (45 seconds):

    podman compose stop simulator

Restart it with podman compose start simulator.
Stop the stack with podman compose down. The database volume is retained.

Requires a Compose provider for Podman. Docker Compose can also be used. This development setup is not production hardened.
