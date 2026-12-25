class LLMError(RuntimeError):
    """Base error raised by the AI provider client."""


class LLMAuthenticationError(LLMError):
    """The configured API key was rejected by the provider."""


class LLMRateLimitError(LLMError):
    """The provider rejected the request because of quota or rate limits."""
