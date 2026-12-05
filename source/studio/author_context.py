"""External author calls may never fall back to an internal language model."""
from contextvars import ContextVar

external_author = ContextVar('studio_external_author', default=False)
prepared_id = ContextVar('studio_prepared_id', default=None)
request_id = ContextVar('studio_request_id', default=None)
