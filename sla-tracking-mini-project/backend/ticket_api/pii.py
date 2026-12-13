"""Mask personally identifiable information before sending text to an LLM."""

import re

EMAIL_PLACEHOLDER = "[EMAIL]"
PHONE_PLACEHOLDER = "[PHONE]"

_EMAIL_PATTERN = re.compile(
    r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?![\w.-])"
)

# Indian mobile numbers: optional +91/91/0 prefix followed by 10 digits.
_INDIAN_MOBILE_PATTERN = re.compile(
    r"(?<!\d)(?:\+?91[\s.-]?|0)?[6-9]\d{4}[\s.-]?\d{5}(?!\d)"
)

# International numbers that start with a country code, e.g. +1 415 555 2671.
_INTERNATIONAL_PHONE_PATTERN = re.compile(
    r"(?<!\d)\+\d{1,3}(?:[\s.-]?\(?\d{1,4}\)?){2,5}(?!\d)"
)


def mask_pii(text: str) -> str:
    """Return text with email addresses and phone numbers replaced."""
    if not text:
        return text

    masked = _EMAIL_PATTERN.sub(EMAIL_PLACEHOLDER, text)
    masked = _INDIAN_MOBILE_PATTERN.sub(PHONE_PLACEHOLDER, masked)
    masked = _INTERNATIONAL_PHONE_PATTERN.sub(PHONE_PLACEHOLDER, masked)
    return masked
