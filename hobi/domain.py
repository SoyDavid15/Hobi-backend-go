import re
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Hobby = Literal[
    "Fotografía",
    "Dibujo",
    "Cocina",
    "Deporte",
    "Música",
    "Lectura",
    "Jardinería",
    "Manualidades",
]
Identifier = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]
Label = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
]
Step = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)
]


class Problem(Exception):
    def __init__(self, status: int, code: str):
        self.status = status
        self.code = code
        super().__init__(code)


class StrictModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, frozen=True, hide_input_in_errors=True
    )


class ChallengeRequest(StrictModel):
    day: str = ""
    interests: list[Hobby] = Field(min_length=3, max_length=8)
    recent: list[Identifier] = Field(default_factory=list, max_length=100)
    previous_id: Identifier | None = Field(default=None, alias="previousId")

    def check(self, now: datetime, swap: bool) -> None:
        if swap != bool(self.previous_id) or len(set(self.interests)) != len(
            self.interests
        ):
            raise Problem(400, "invalid_request")
        # A calendar date that exists right now in one of the UTC−12 to UTC+14 zones.
        earliest = (now - timedelta(hours=12)).date()
        if self.day not in {
            earliest.isoformat(),
            (now + timedelta(hours=14)).date().isoformat(),
            now.date().isoformat(),
        }:
            raise Problem(400, "invalid_day")


class Draft(StrictModel):
    hobby: Hobby
    title: Label
    description: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)
    ]
    minutes: int = Field(ge=5, le=15)
    place: Label
    steps: list[Step] = Field(min_length=3, max_length=3)

    def build(self, allowed: list[str], recent: list[str]) -> "Challenge":
        evidence = self.steps[2].lower()
        if (
            self.hobby not in allowed
            or "foto" not in evidence
            or "galería" in evidence
            or "galeria" in evidence
        ):
            raise ValueError("invalid evidence or hobby")
        digest = sha256(f"{self.hobby}:{self.title}".lower().encode()).hexdigest()[:24]
        if digest in recent:
            raise ValueError("repeated challenge")
        return Challenge(id=digest, **self.model_dump())


class Challenge(Draft):
    id: Identifier


class CompletionRequest(StrictModel):
    day: str
    challenge_id: Identifier = Field(alias="challengeId")
    photo_path: Annotated[
        str, StringConstraints(pattern=r"^[a-zA-Z0-9_./-]{1,240}$")
    ] = Field(alias="photoPath")

    def check(self, now: datetime, uid: str):
        prefix = f"{uid}/{self.day}/{self.challenge_id}/"
        filename = self.photo_path.removeprefix(prefix)
        if (
            not self.photo_path.startswith(prefix)
            or "/" in filename
            or filename in ("", ".", "..")
        ):
            raise Problem(400, "invalid_request")

        # Offline uploads carry their original local day. The RPC still requires
        # this account's assignment, challenge ID and stored photo for that day.
        capture = re.fullmatch(r"([0-9]{13})_(-?[0-9]{1,3})[.]jpg", filename)
        if capture:
            millis, offset = map(int, capture.groups())
            taken = datetime.fromtimestamp(millis / 1000, UTC)
            if (
                not -720 <= offset <= 840
                or taken > now + timedelta(minutes=2)
                or (taken + timedelta(minutes=offset)).date().isoformat() != self.day
            ):
                raise Problem(400, "invalid_day")
        elif self.day not in {
            (now - timedelta(hours=12)).date().isoformat(),
            now.date().isoformat(),
            (now + timedelta(hours=14)).date().isoformat(),
        }:
            raise Problem(400, "invalid_day")
