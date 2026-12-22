"""What can go wrong when Jimmy uses a user's key with a provider."""


class KeyRejected(Exception):
    """The provider says the key is wrong, turned off, or not allowed to do this."""


class OutOfCredit(Exception):
    """The user's account has no credit left, or has reached its spending limit."""


class RateLimited(Exception):
    """The user's account has made too many requests, or sent too much text, for now."""


class ModelUnavailable(Exception):
    """The key can't use this model."""


class ProviderUnavailable(Exception):
    """The provider didn't give a usable answer."""
