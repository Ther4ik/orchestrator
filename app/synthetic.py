"""Детерминированное заполнение отсутствующих средств модели A."""
from decimal import Decimal
from hashlib import sha256


def synthetic_funds(account: str, im: Decimal, offset: Decimal, span: Decimal) -> Decimal:
    seed = int(sha256(account.encode("utf-8")).hexdigest()[:8], 16)
    u = Decimal(seed % 1_000_000) / 1_000_000
    return im * (offset + span * u)

