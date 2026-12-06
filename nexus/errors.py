class NexusError(Exception):
    """Base class for expected, user-facing failures."""

    exit_code = 1


class ValidationError(NexusError):
    exit_code = 2


class NotFoundError(NexusError):
    exit_code = 3


class ConflictError(NexusError):
    exit_code = 4


class DatabaseNotInitialized(NexusError):
    exit_code = 1
