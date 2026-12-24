### Fixed
- `/readyz` stays not ready until the API's startup hooks finish, and an action handled before its write connector is registered gets a retryable 503 `startup_pending`. It was stored as advisory for good (#706).
