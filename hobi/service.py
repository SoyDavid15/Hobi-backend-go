import asyncio
import secrets
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Protocol

from .domain import Challenge, ChallengeRequest, Draft, Problem
from .storage import State, Store


class Generator(Protocol):
    async def generate(self, day: str, interests: list[str]) -> Draft: ...


def utcnow():
    return datetime.now(UTC)


class Daily:
    def __init__(self, store: Store, ai: Generator | None, clock=utcnow):
        self.store = store
        self.ai = ai
        self.clock = clock

    async def execute(
        self, user: str, request: ChallengeRequest, swap: bool
    ) -> Challenge:
        request.check(self.clock(), swap)
        key = f"{user}/{request.day}"
        lease = secrets.token_hex(16)
        previous = request.previous_id or ""

        def reserve(state: State):
            current = state.challenge
            if previous and state.completed:
                raise Problem(409, "already_completed")
            if previous and previous != state.replaced:
                if state.replaced:
                    raise Problem(409, "already_swapped")
                if not current or previous != current.id:
                    raise Problem(409, "challenge_mismatch")
            elif current:
                return None, current
            if self.ai is None:
                raise Problem(503, "unconfigured")
            now = self.clock()
            if state.until > now:
                raise Problem(409, "in_progress")
            allowed = [
                h for h in request.interests if not current or h != current.hobby
            ]
            return replace(
                state, lease=lease, until=now + timedelta(minutes=1)
            ), allowed

        async with asyncio.timeout(5):
            selection = await self.store.update(key, reserve)
        if isinstance(selection, Challenge):
            return selection

        result = None

        def commit(state: State):
            if state.lease != lease:
                raise Problem(409, "in_progress")
            if result is None:
                return State(state.challenge, state.replaced), None
            return State(result, previous), None

        # Only the lease owner may save or release. Never call a paid model in a transaction.
        try:
            async with asyncio.timeout(25):
                draft = await self.ai.generate(request.day, selection)
                result = draft.build(selection, request.recent)
        except Exception:  # noqa: BLE001 - never propagate provider error bodies
            raise Problem(502, "generation_failed") from None
        finally:
            async with asyncio.timeout(7):
                await self.store.update(key, commit)
        return result
