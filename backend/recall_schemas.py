"""HTTP and model schemas for memory conversations."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from backend.schemas import NPC, PositiveInt, StrictModel


class RecallRequest(StrictModel):
    scope_kind: Literal["world", "rescue"]
    scope_id: str
    player_id: Annotated[str, Field(pattern=r"^player_[a-z0-9][a-z0-9_-]{0,55}$")]
    epoch: PositiveInt
    npc_id: NPC
    request_id: str
    question: Annotated[str, Field(min_length=1, max_length=1000)]

    @field_validator("scope_id", "request_id")
    @classmethod
    def uuid_string(cls, value):
        return str(UUID(value))

    @field_validator("question")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError("Empty question")
        return value

    @model_validator(mode="after")
    def rescue_epoch(self):
        if self.scope_kind == "rescue" and self.epoch != 1:
            raise ValueError("Rescue saves do not have reset epochs")
        return self


class RecallAnswer(StrictModel):
    npc_dialogue: Annotated[str, Field(min_length=1, max_length=500)]
    cited_memory_ids: Annotated[list[PositiveInt], Field(max_length=3)]

    @field_validator("npc_dialogue")
    @classmethod
    def meaningful_dialogue(cls, value):
        if not value.strip():
            raise ValueError("Empty NPC answer")
        return value


class MemorySource(StrictModel):
    memory_id: PositiveInt
    summary_text: str
    source_kind: Literal["RULE"]
    event_kind: str | None
    source_request_id: str
    source_event_id: str | None
    created_revision: PositiveInt


class RecallProvider(StrictModel):
    mode: Literal["stub", "maas"]
    model: str
    request_ids: list[str]
    model_calls: int
    prompt_tokens: int | None
    completion_tokens: int | None
    prompt_version: str


class RecallResponse(RecallAnswer):
    scope_kind: Literal["world", "rescue"]
    scope_id: str
    epoch: PositiveInt
    npc_id: NPC
    request_id: str
    game_revision: int
    turn_index: PositiveInt | None
    memory_enabled: bool
    recent_turns: int
    recent_window_available: bool
    common_context_sha256: str
    supplied_memory_ids: list[PositiveInt]
    sources: list[MemorySource]
    provider: RecallProvider
