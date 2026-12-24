import os
from dataclasses import dataclass
from pathlib import Path

MIN_TOKEN_LENGTH = 32


@dataclass(frozen=True)
class Settings:
    api_token: str
    ai_base_url: str = ""
    ai_api_key: str = ""
    ai_model: str = ""
    ai_project: str | None = None
    data_dir: Path = Path("data")
    max_upload_bytes: int = 4096 * 1024 * 1024
    min_free_bytes: int = 10 * 1024**3

    def __post_init__(self) -> None:
        if len(self.api_token) < MIN_TOKEN_LENGTH:
            raise ValueError(f"API_TOKEN must be at least {MIN_TOKEN_LENGTH} characters long")
        if self.ai_api_key and not (self.ai_base_url and self.ai_model):
            raise ValueError("AI_API_KEY needs AI_BASE_URL and AI_MODEL")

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
            min_free_bytes=int(env.get("MIN_FREE_GB") or 10) * 1024**3,
        )
