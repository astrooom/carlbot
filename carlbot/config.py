"""Settings, read from the environment or a local .env file."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def load_env_file(path: Path = Path(".env")) -> None:
    """Load KEY=value lines without overriding variables that are already set."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("'\""))


@dataclass(frozen=True)
class Settings:
    owner_name: str = "Kim"
    approval_secret: str = ""
    app_password: str = ""
    conversation_model: str = "claude-sonnet-5-5"
    judge_model: str = "claude-haiku-5-5"
    planning_model: str = "claude-opus-5-6"
    max_call_seconds: int = 600
    daily_cap_sek: float = 50.0
    max_calls_per_number_per_day: int = 3
    min_seconds_between_redials: int = 120
    owner_reply_seconds: int = 45
    retention_days: int = 30
    data_dir: Path = Path("data")
    sek_per_usd: float = 10.0

    @classmethod
    def from_env(cls) -> Settings:
        load_env_file()
        values = {}
        for name, field in cls.__dataclass_fields__.items():
            raw = os.environ.get(name.upper())
            if raw:
                values[name] = type(field.default)(raw)
        return cls(**values)

    def require_password(self) -> str:
        if len(self.app_password) < 12 or self.app_password == "change-me-please":
            raise RuntimeError("Set APP_PASSWORD in .env to at least 12 characters")
        return self.app_password

    def require_approval_secret(self) -> bytes:
        if len(self.approval_secret) < 32 or self.approval_secret == "change-me":
            raise RuntimeError("Set APPROVAL_SECRET in .env (create one with: openssl rand -hex 32)")
        return self.approval_secret.encode()
