"""Shared test setup: keep tests offline and silent."""
import os

os.environ.setdefault("LANGSMITH_TRACING", "false")
