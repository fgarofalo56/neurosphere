"""Tool-call guard routes and state (PRP-113).

Deliberately import-free: the copilot engine and the MCP modules read
:mod:`neurosphere_api.governance.enforcement.tools.state`, and the copilot/MCP import-graph guard
(``tests/security/interaction_access``) walks every package ``__init__`` on that path. The router
is registered from ``neurosphere_api.routers`` through :mod:`.router`.
"""
