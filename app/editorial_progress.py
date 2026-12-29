"""Transient progress for Studio's single verification worker, never narration."""
from contextvars import ContextVar

_observer = ContextVar("verification_observer", default=None)


def progress(**fields):
    observer = _observer.get()
    if observer:
        observer(fields)


def observe(callback):
    return _observer.set(callback)


def reset(token):
    _observer.reset(token)
