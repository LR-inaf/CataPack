"""Exceptions raised by the public API; no library function exits Python."""


class CataPackError(Exception):
    """Base exception for expected catalog-processing failures."""


class CatalogError(CataPackError, ValueError):
    """Invalid schema, ambiguous input format or malformed catalog."""


class MatchError(CataPackError, ValueError):
    """Invalid matching configuration or coordinates."""


class CandidateLimitError(MatchError):
    """The requested search would exceed the candidate-pair budget."""


class CancelledError(CataPackError):
    """The caller cancelled the operation."""
