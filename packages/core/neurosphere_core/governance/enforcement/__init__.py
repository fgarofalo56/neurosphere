"""Governance enforcement compilers (PRP-112 onward).

A published policy plus an enforcement binding compile here into a typed plan for one
enforcement point. :mod:`.gateway` serves the APIM gateway point (PRP-112); PRP-113 adds the tool
and MCP points. Nothing here talks to a gateway or writes state: connectors render and apply the
plans, the action executor runs them.
"""
