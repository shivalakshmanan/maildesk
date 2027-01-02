"""Settings come from config.yaml, secrets from the environment. Neither file is in the repository."""
from __future__ import annotations

import os
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel, Field


class Account(BaseModel):
    name: str
    host: str
    user_env: str
    password_env: str

    def credentials(self) -> tuple[str, str]:
        user, password = os.environ.get(self.user_env, ""), os.environ.get(self.password_env, "")
        if not user or not password:
            raise RuntimeError(f"{self.name}: set {self.user_env} and {self.password_env}")
        return user, password


class Schedule(BaseModel):
    times: list[time] = [time(6, 40), time(18, 10)]
    retry_minutes: int = 18                 # keep retrying a mailbox that fails, then report what was read
    late_minutes: int = 180                 # after an outage, still run a missed check this late
    hourly_from: time = time(7, 30)         # hourly checks use code only and speak up only for clear cases
    hourly_until: time = time(21, 30)


class AI(BaseModel):
    model: str = "gemini-3.8-flash"
    max_output_tokens: int = 4000
    monthly_cap_usd: float = 2.0
    usd_per_million_input: float = 1.50
    usd_per_million_output: float = 7.50    # thinking tokens are billed as output


class Reading(BaseModel):
    """The weekly issue. Off until you switch it on."""
    enabled: bool = False                   # make an issue every week
    announce: bool = False                  # and send its link; leave off until a trial issue was good
    title: str = "Stet"
    weekday: int = Field(6, ge=0, le=6)     # 0 is Monday, 6 is Sunday
    at: time = time(8, 0)
    picks: int = Field(7, ge=3, le=12)      # one of them is a surprise
    news_lines: int = Field(5, ge=0, le=10)
    news_from: list[str] = ["News"]         # the sections that news lines may come from
    interests: list[str] = []
    avoid: list[str] = []
    at_most_from: dict[str, int] = {}       # region -> how many picks, and how many news lines, may be about it
    sections: dict[str, list[str]] = {}     # section -> words in a sender's name or domain; only these senders are read
    paywalled: list[str] = []               # sites whose links should say so
    model: str = "gemini-3.5-flash-lite"
    monthly_cap_usd: float = 0.75           # part of the cap above, so reading can never use up the warnings' share
    usd_per_million_input: float = 0.30
    usd_per_million_output: float = 2.50


class Settings(BaseModel):
    timezone: str = "UTC"
    site_url: str = "http://localhost:8000"
    accounts: list[Account] = []
    schedule: Schedule = Schedule()
    ai: AI = AI()
    protected_brands: dict[str, list[str]] = {}
    reading: Reading = Reading()

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


def load(path: str | Path | None = None) -> Settings:
    path = Path(path or os.environ.get("MAILDESK_CONFIG", "config.yaml"))
    return Settings.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})


def database_path() -> str:
    return os.environ.get("MAILDESK_DB", "data/maildesk.db")
