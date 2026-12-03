"""Domain errors mapped to HTTP status codes by the API layer."""


class DomainError(Exception):
    """Base class for expected request failures."""


class BadRequest(DomainError):
    """The request conflicts with ledger or validation rules."""


class Unauthorized(DomainError):
    """Credentials were missing or wrong."""


class NotFound(DomainError):
    """The resource does not exist for this user."""


class Conflict(DomainError):
    """The request collides with an existing record."""
