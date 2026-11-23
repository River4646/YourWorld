from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")
    app_mode: Literal["local", "cloud"]
    app_profile: Literal["demo", "benchmark"]
    model_mode: Literal["stub", "maas"]
    database_url: SecretStr
    redis_url: SecretStr
    demo_access_token: SecretStr = Field(min_length=1)
    admin_token: SecretStr = Field(min_length=1)
    seed_version: Literal["demo_v1"] = "demo_v1"
    persona_version: str = "persona_v1"
    prompt_version: str = "prompt_v1"
    rule_version: str = "rule_v1"

    @model_validator(mode="after")
    def supported_mode(self):
        if self.app_mode != "local" or self.model_mode != "stub":
            raise ValueError("This milestone supports local stub mode only; no cloud or model fallback.")
        return self


@lru_cache
def settings() -> Settings:
    return Settings()
