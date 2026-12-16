# Reference

> Generated file. Do not edit; run `uv run python docs/reference/generate.py`.
> Source commit: `58a0da920488cc507d72dc315ecd3ea523c2c47c`. Generated: 2026-12-15.
> Sources: see each page.

Generated reference pages. They are rebuilt from committed inputs and checked for drift by `tests/docs/test_reference_coverage.py`.

| Page | Contents | Count |
|---|---|---|
| [API reference](api.md) | Every REST operation plus the error taxonomy | 284 operations |
| [Connector SDK (Python)](sdk-python.md) | Public symbols of the Python SDK | 52 symbols |
| [Connector SDK (TypeScript)](sdk-ts.md) | Exports of the TypeScript SDK | 41 symbols |
| [MCP reference](mcp.md) | Tools with scope requirements, and resources | 7 tools |

## Regenerating

Run `uv run python docs/reference/generate.py`. Pages are stamped from `SOURCE_STAMP.json`, which records a hash of the inputs and the last commit that touched them; it is refreshed only when the inputs change, so a second run produces no diff.
