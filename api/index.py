"""Vercel entrypoint: exposes the FastAPI app as the /api serverless function."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.fastapi import app  # noqa: E402,F401  (Vercel looks for `app`)
