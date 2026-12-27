from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol, TypeVar

from .domain import Challenge, Problem

NO_LEASE = datetime.min.replace(tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class State:
    challenge: Challenge | None = None
    replaced: str = ""
    lease: str = ""
    until: datetime = NO_LEASE


T = TypeVar("T")
# A transaction can replay this callback. No external requests or mutations inside.
Change = Callable[[State], tuple[State | None, T]]


class Store(Protocol):
    async def update(self, key: str, change: Change[T]) -> T: ...


class Memory:
    """One local event loop and test profile. No yield inside the critical section."""

    def __init__(self):
        self.states: dict[str, State] = {}

    async def update(self, key: str, change: Change[T]) -> T:
        state, result = change(self.states.get(key, State()))
        if state is not None:
            self.states[key] = state
        return result


def decode_state(data: dict) -> State:
    # Keep the original Go field names, including anonymous embedded Draft fields.
    assignment = data.get("Assignment") or {}
    raw = assignment.get("Challenge") or {}
    challenge = None
    if raw.get("ID"):
        fields = raw.get("Draft") or raw
        challenge = Challenge(
            id=raw["ID"],
            **{k: fields[k.capitalize()] for k in Challenge.model_fields if k != "id"},
        )
    return State(
        challenge,
        assignment.get("ReplacedID", ""),
        data.get("Lease", ""),
        data.get("Until") or NO_LEASE,
    )


def encode_state(state: State) -> dict:
    raw = {}
    if state.challenge:
        raw = {
            ("ID" if k == "id" else k.capitalize()): v
            for k, v in state.challenge.model_dump().items()
        }
    return {
        "Assignment": {"Challenge": raw, "ReplacedID": state.replaced},
        "Lease": state.lease,
        "Until": state.until,
    }


class Firestore:
    def __init__(self, db):
        self.db = db

    async def update(self, key: str, change: Change[T]) -> T:
        from google.api_core.exceptions import (
            Aborted,
            AlreadyExists,
            FailedPrecondition,
            NotFound,
        )

        # A single document is authoritative. A cache hit needs only one strongly consistent read.
        # Creation and updates are conditional, so a competing writer forces a re-read.
        ref = self.db.collection("dailyChallenges").document(key)
        for _ in range(4):
            snapshot = await ref.get(timeout=4)
            prior = decode_state(snapshot.to_dict()) if snapshot.exists else State()
            state, result = change(prior)
            if state is None:
                return result
            data = encode_state(state)
            try:
                if snapshot.exists:
                    version = self.db.write_option(
                        last_update_time=snapshot.update_time
                    )
                    await ref.update(data, option=version, timeout=4)
                else:
                    await ref.create(data, timeout=4)
            except (Aborted, AlreadyExists, FailedPrecondition, NotFound):
                continue
            return result
        raise Problem(409, "in_progress")
