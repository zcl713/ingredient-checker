"""Entry point for hosts that start the app as `uvicorn app:app` from the repo root.

The real application lives in src/ingredient_checker/app.py. This shim puts src/ on the import
path first, so it works with Cloud Run buildpacks as well as the Dockerfile.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from ingredient_checker.app import app  # noqa: E402,F401
