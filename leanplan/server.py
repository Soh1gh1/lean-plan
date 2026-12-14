"""Stable server factory; HTTP implementation lives in the transport adapter."""

from .transport.http import create_server

__all__ = ["create_server"]
