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
    maas_api_key: SecretStr = SecretStr("")
    maas_base_url: Literal["https://api.modelarts-maas.com/v2/chat/completions"] = "https://api.modelarts-maas.com/v2/chat/completions"
    maas_model: Literal["deepseek-v4.1-flash-1017"] = "deepseek-v4.1-flash-1017"

    @model_validator(mode="after")
    def supported_mode(self):
        if self.app_mode != "local":
            raise ValueError("This milestone supports local storage only; cloud deployment is not implemented.")
        if self.model_mode == "maas" and not self.maas_api_key.get_secret_value().strip():
            raise ValueError("MaaS mode requires a locally configured MAAS_API_KEY; no stub fallback.")
        return self


@lru_cache
def settings() -> Settings:
    return Settings()
