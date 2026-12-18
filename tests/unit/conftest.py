"""
Minimal conftest for unit tests.

Unit tests in this directory are self-contained and do NOT require MongoDB or
the live FastAPI application. Running with --noconftest skips this file, so
export SECRET_KEY and PIN_HMAC_SECRET explicitly in that case.
"""

import os

os.environ.setdefault("PIN_HMAC_SECRET", "test_pin_hmac_secret_for_testing_only")
