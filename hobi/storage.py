from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol, TypeVar

import httpx

from .domain import Challenge, Problem

NO_LEASE = datetime.min.replace(tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class State:
    challenge: Challenge | None = None
    replaced: str = ""
    lease: str = ""
    until: datetime = NO_LEASE
    completed: bool = False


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
    raw = data.get("challenge")
    return State(
        Challenge.model_validate(raw) if raw else None,
        data["replaced"],
        data["lease"],
        datetime.fromisoformat(data["lease_until"])
        if data["lease_until"]
        else NO_LEASE,
        data["completed"],
    )


def encode_state(state: State) -> dict:
    return {
        "challenge": state.challenge.model_dump(mode="json")
        if state.challenge
        else None,
        "replaced": state.replaced,
        "lease": state.lease,
        "lease_until": state.until.isoformat() if state.until != NO_LEASE else None,
        "completed": state.completed,
    }


class Supabase:
    """PostgREST compare-and-swap; no network/model calls inside the state callback."""

    def __init__(self, client: httpx.AsyncClient, url: str, secret: str):
        self.client = client
        self.url = url + "/rest/v1/daily_assignments"
        self.headers = {"apikey": secret, "Prefer": "return=representation"}

    async def update(self, key: str, change: Change[T]) -> T:
        user, day = key.split("/", 1)
        filters = {"user_id": f"eq.{user}", "day": f"eq.{day}"}
        for _ in range(4):
            response = await self.client.get(
                self.url, params=filters, headers=self.headers
            )
            response.raise_for_status()
            rows = response.json()
            row = rows[0] if rows else None
            state, result = change(decode_state(row) if row else State())
            if state is None:
                return result
            data = encode_state(state)
            if row is None:
                response = await self.client.post(
                    self.url,
                    headers=self.headers,
                    json={**data, "user_id": user, "day": day, "version": 1},
                )
                if (
                    response.status_code == 409
                    and response.json().get("code") == "23505"
                ):
                    continue
            else:
                response = await self.client.patch(
                    self.url,
                    headers=self.headers,
                    params={**filters, "version": f"eq.{row['version']}"},
                    json={**data, "version": row["version"] + 1},
                )
            response.raise_for_status()
            if response.json():
                return result
        raise Problem(409, "in_progress")

    async def complete(self, user: str, day: str, challenge_id: str, photo_path: str):
        response = await self.client.post(
            self.url.rsplit("/", 1)[0] + "/rpc/complete_hobi_challenge",
            headers=self.headers,
            json={
                "p_user": user,
                "p_day": day,
                "p_challenge": challenge_id,
                "p_photo": photo_path,
            },
        )
        response.raise_for_status()
        result = response.json()
        if "error" in result:
            raise Problem(409, result["error"])
        return result
