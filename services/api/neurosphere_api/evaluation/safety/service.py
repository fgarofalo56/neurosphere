"""Small glue of the safety-record routes: the audit correlation id."""

from fastapi import Request

from neurosphere_api.middleware import correlation_id_of

__all__ = ["correlation_of"]


def correlation_of(request: Request) -> str:
    return "corr-" + correlation_id_of(request.scope).replace("-", "")
