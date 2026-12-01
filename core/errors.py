"""Shared exception types for the core engine and providers."""


class CoreError(Exception):
    """Base class for all project errors."""


class ConfigurationError(CoreError):
    """Raised when a component is misconfigured (missing key, bad URL...)."""


class ProviderError(CoreError):
    """Raised when a transcription/translation provider fails after retries."""


class ProtocolError(CoreError):
    """Raised when an incoming WebSocket message violates the protocol."""
