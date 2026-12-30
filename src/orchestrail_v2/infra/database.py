"""Database configuration is private, including invalid URLs and SQL parameters."""

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


def database_url(value):
    try:
        return make_url(value)
    except (ArgumentError, TypeError, ValueError):
        pass
    raise ValueError("invalid database URL")


def engine_for(value, **options):
    url = database_url(value)
    try:
        return create_engine(url, hide_parameters=True, **options)
    except (ArgumentError, TypeError, ValueError):
        pass
    raise ValueError("invalid database configuration")
