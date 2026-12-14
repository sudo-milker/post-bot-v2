"""Wall-clock schedules: skip nonexistent times, use only the first fall-back occurrence."""

from datetime import datetime, timedelta, timezone
from importlib.resources import files
from typing import Annotated
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

with (files("tzdata") / "zoneinfo" / "America" / "Chicago").open("rb") as zone_file:
    ZONE = ZoneInfo.from_file(zone_file, key="America/Chicago")
UTC = timezone.utc


class Schedule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool = False
    weekdays: list[Annotated[int, Field(strict=True, ge=0, le=6)]] = Field(default_factory=list, max_length=7)
    times: list[Annotated[str, Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")]] = Field(
        default_factory=list, max_length=24
    )

    @field_validator("weekdays", "times")
    @classmethod
    def distinct(cls, values):
        return sorted(set(values))

    @model_validator(mode="after")
    def complete(self):
        if self.enabled and (not self.weekdays or not self.times):
            raise ValueError("schedule_requires_days_and_times")
        return self


def next_slot(after: datetime, weekdays, times):
    if after.tzinfo is None:
        raise ValueError("aware_clock_required")
    after = after.astimezone(UTC)
    local = after.astimezone(ZONE)
    candidates = []
    for offset in range(9):
        day = local.date() + timedelta(days=offset)
        if day.weekday() not in weekdays:
            continue
        for value in times:
            hour, minute = map(int, value.split(":"))
            wall = datetime(day.year, day.month, day.day, hour, minute)
            first = wall.replace(tzinfo=ZONE, fold=0).astimezone(UTC)
            if first.astimezone(ZONE).replace(tzinfo=None) != wall:
                continue
            if first > after:
                candidates.append((first, day.isoformat() + "T" + value))
    return min(candidates) if candidates else None
