### Fixed
- **api:** `websockets` is now an explicit runtime dependency of `services/api`. Plain `uvicorn`
  has no WebSocket library, so the API images logged "No supported WebSocket library detected"
  and returned 404 for `/api/v1/realtime/ws`. A new test fails if uvicorn cannot resolve a
  WebSocket protocol class.

### Security
- Bumped `filelock` to 4.3.3 in `uv.lock` to clear the pip-audit findings on 4.2.4.
