import os
from dataclasses import dataclass
from pathlib import Path

MIN_TOKEN_LENGTH = 32


@dataclass(frozen=True)
class Settings:
    api_token: str
    ai_base_url: str
    ai_api_key: str
    ai_model: str
    ai_project: str | None = None
    data_dir: Path = Path("data")
    max_upload_bytes: int = 4096 * 1024 * 1024

    def __post_init__(self) -> None:
        if len(self.api_token) < MIN_TOKEN_LENGTH:
            raise ValueError(f"API_TOKEN must be at least {MIN_TOKEN_LENGTH} characters long")
        for name in ("ai_base_url", "ai_api_key", "ai_model"):
            if not getattr(self, name):
                raise ValueError(f"{name.upper()} is not set")

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ
        return cls(
            api_token=env.get("API_TOKEN", ""),
            ai_base_url=env.get("AI_BASE_URL", ""),
            ai_api_key=env.get("AI_API_KEY", ""),
            ai_model=env.get("AI_MODEL", ""),
            ai_project=env.get("AI_PROJECT") or None,
            data_dir=Path(env.get("DATA_DIR") or "data"),
            max_upload_bytes=int(env.get("MAX_UPLOAD_MB") or 4096) * 1024 * 1024,
        )
