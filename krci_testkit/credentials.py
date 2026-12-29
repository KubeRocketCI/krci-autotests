"""The form of a secret value that goes into a request header."""


def fits_a_header(value: str) -> bool:
    """Whether the HTTP libraries accept the value. They quote a value they refuse
    in the error, so a secret needs this check before it reaches them."""
    return value.isascii() and value.isprintable()
