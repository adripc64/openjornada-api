"""PIN generation, hashing, and assignment."""

import hashlib
import hmac
import secrets
from datetime import datetime, timezone

from pymongo.errors import DuplicateKeyError

from ..database import db
from ..utils.secrets import PIN_HMAC_SECRET

_PIN_ALPHABET = "0123456789"
_TRIVIAL_PINS = {
    "000000", "111111", "222222", "333333", "444444",
    "555555", "666666", "777777", "888888", "999999",
    "012345", "123456", "234567", "345678", "456789",
    "987654", "876543", "765432", "654321", "543210",
}


def hash_pin(pin: str) -> str:
    """Return deterministic HMAC-SHA256 hex digest for a six-digit PIN."""
    return hmac.new(PIN_HMAC_SECRET.encode(), pin.encode(), hashlib.sha256).hexdigest()


def generate_pin() -> str:
    """Generate a six-digit PIN, excluding common trivial sequences."""
    while True:
        pin = "".join(secrets.choice(_PIN_ALPHABET) for _ in range(6))
        if pin not in _TRIVIAL_PINS:
            return pin


async def assign_pin(worker: dict, *, max_attempts: int = 20) -> tuple[str, datetime]:
    """Assign a unique PIN, retrying collisions from the partial unique index."""
    for _ in range(max_attempts):
        pin = generate_pin()
        updated_at = datetime.now(timezone.utc)
        try:
            result = await db.Workers.update_one(
                {"_id": worker["_id"]},
                {"$set": {"pin_hash": hash_pin(pin), "pin_updated_at": updated_at}},
            )
            if result.matched_count != 1:
                raise RuntimeError("Worker disappeared while assigning PIN")
            worker["pin_hash"] = hash_pin(pin)
            worker["pin_updated_at"] = updated_at
            return pin, updated_at
        except DuplicateKeyError:
            continue
    raise RuntimeError("Unable to allocate a unique worker PIN")
