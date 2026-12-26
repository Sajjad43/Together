"""Shared, value-redacting parsers for local configuration."""
import os


def boolean(name: str, default: str = 'false') -> bool:
    raw = os.getenv(name, default).strip().lower()
    if raw in ('true', '1', 'yes', 'on'):
        return True
    if raw in ('false', '0', 'no', 'off'):
        return False
    raise ValueError(f'{name} must be a boolean.')
