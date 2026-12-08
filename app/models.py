"""Вердикты и причины из прототипа диспетчера."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class Verdict(str, Enum):
    RUN = "run"
    QUEUE = "queue"
    REJECT = "reject"


@dataclass(frozen=True)
class Reason:
    code: str
    text: str
    blocked_by: str | None = None

    def to_dict(self):
        return {"code": self.code, "text": self.text, "blocked_by": self.blocked_by}


@dataclass
class Decision:
    verdict: Verdict
    reasons: list[Reason] = field(default_factory=list)

    def to_dict(self):
        return {"verdict": self.verdict.value, "reasons": [reason.to_dict() for reason in self.reasons]}

