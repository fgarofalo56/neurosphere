"""Identity projection and runner binding for the ``entra_identity`` connector (PRP-118)."""

from neurosphere_workers.projections.identity.binding import BINDING, bind_entra_identity
from neurosphere_workers.projections.identity.projection import IdentityProjection

__all__ = ["BINDING", "IdentityProjection", "bind_entra_identity"]
