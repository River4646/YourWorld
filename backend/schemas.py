from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator

NPC = Literal["npc_blacksmith", "npc_informant", "npc_guard_captain"]
Action = Literal["show_guard_badge", "bargain", "unlock_forge", "buy_blackmarket_pass", "threaten"]
StateKey = Literal["player_has_guard_badge", "player_gold", "blacksmith_discount_rate", "secret_forge_unlocked", "blackmarket_pass_status", "town_alert_level", "player_wanted_status", "guard_attitude", "bargain_completed"]
PositiveInt = Annotated[StrictInt, Field(ge=1)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class WorldRequest(StrictModel):
    world_id: str
    player_id: str

    @field_validator("world_id", check_fields=False)
    @classmethod
    def uuid_string(cls, value):
        return str(UUID(value))


class CreateWorld(WorldRequest):
    seed_version: str


class Interact(WorldRequest):
    request_id: str
    epoch: PositiveInt
    npc_id: NPC
    player_input: Annotated[str, Field(min_length=1, max_length=1000)]
    bypass_cache: StrictBool

    @field_validator("request_id")
    @classmethod
    def request_uuid(cls, value):
        return str(UUID(value))

    @field_validator("player_input")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError("Empty player input")
        return value


class Reset(WorldRequest):
    request_id: str
    expected_epoch: PositiveInt

    @field_validator("request_id")
    @classmethod
    def request_uuid(cls, value):
        return str(UUID(value))


class Emotion(StrictModel):
    trust: Annotated[StrictInt, Field(ge=0, le=100)]
    anger: Annotated[StrictInt, Field(ge=0, le=100)]
    fear: Annotated[StrictInt, Field(ge=0, le=100)]
    joy: Annotated[StrictInt, Field(ge=0, le=100)]


class ProposedAction(StrictModel):
    action: Action


class MemoryAnchor(StrictModel):
    anchor_key: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9:_-]{0,63}$", max_length=64)]
    summary_text: Annotated[str, Field(min_length=1, max_length=300)]
    keywords: Annotated[list[Annotated[str, Field(min_length=1, max_length=32)]], Field(min_length=1, max_length=8)]
    importance_score: Annotated[float | int, Field(ge=0, le=1)]

    @field_validator("keywords")
    @classmethod
    def unique_keywords(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("Duplicate keyword")
        return value

    @field_validator("importance_score", mode="before")
    @classmethod
    def numeric_score(cls, value):
        if type(value) not in (int, float):
            raise ValueError("Expected JSON number")
        return value


class ModelOutput(StrictModel):
    schema_version: Literal["1.0"]
    decision_summary: Annotated[str, Field(min_length=1, max_length=160)]
    npc_dialogue: Annotated[str, Field(min_length=1, max_length=600)]
    is_ooc_attempt: StrictBool
    proposed_actions: Annotated[list[ProposedAction], Field(max_length=1)]
    memory_anchor_to_save: MemoryAnchor | None


class WorldResponse(StrictModel):
    status: Literal["success"] = "success"
    world_id: str
    player_id: str
    epoch: PositiveInt
    revision: Annotated[StrictInt, Field(ge=0)]


class CreateResponse(WorldResponse):
    seed_version: Literal["demo_v1"]


class ResetResponse(WorldResponse):
    request_id: str


class Mutation(StrictModel):
    state_key: StateKey
    old_value: StrictBool | StrictInt | float | str
    new_value: StrictBool | StrictInt | float | str
    reason: Annotated[str, Field(min_length=1, max_length=255)]
    source_npc_id: NPC


class ActionResult(StrictModel):
    action: Action
    rule_id: Literal["R_BADGE", "R_BARGAIN", "R_FORGE", "R_PASS", "R_THREAT"]
    outcome: Literal["APPLIED", "NO_OP", "REJECTED"]
    reason_code: Literal["APPLIED", "ALREADY_APPLIED", "WRONG_NPC", "BADGE_REQUIRED", "PLAYER_WANTED", "INSUFFICIENT_TRUST", "INSUFFICIENT_GOLD", "OOC_BLOCKED"]


class RecalledMemory(StrictModel):
    memory_id: PositiveInt
    summary_text: Annotated[str, Field(min_length=1, max_length=300)]
    importance_score: Annotated[float, Field(ge=0, le=1)]
    source_kind: Literal["RULE", "REPORTED"]


class InteractionTelemetry(StrictModel):
    cache_hit: StrictBool
    cache_eligible: StrictBool
    model_calls: Annotated[StrictInt, Field(ge=0)]
    prompt_tokens: Annotated[StrictInt, Field(ge=0)] | None
    completion_tokens: Annotated[StrictInt, Field(ge=0)] | None
    tokens_saved_estimate: Annotated[StrictInt, Field(ge=0)] | None
    latency_ms: Annotated[StrictInt, Field(ge=0)]
    recalled_memories: Annotated[list[RecalledMemory], Field(max_length=3)]
    window_available: StrictBool


class InteractResponse(WorldResponse):
    request_id: str
    npc_id: NPC
    npc_name: Annotated[str, Field(min_length=1, max_length=64)]
    npc_dialogue: Annotated[str, Field(min_length=1, max_length=600)]
    is_ooc_blocked: StrictBool
    current_emotion: Emotion
    world_mutations: list[Mutation]
    action_results: Annotated[list[ActionResult], Field(max_length=1)]
    telemetry: InteractionTelemetry


class WorldState(StrictModel):
    state_key: StateKey
    state_name: str
    state_value: StrictBool | StrictInt | float | str
    updated_revision: Annotated[StrictInt, Field(ge=0)]


class MemoryDisplay(RecalledMemory):
    created_revision: PositiveInt


class NpcStatus(StrictModel):
    npc_name: str
    current_emotion: Emotion
    memory_anchors: Annotated[list[MemoryDisplay], Field(max_length=5)]


class Metrics(StrictModel):
    completed_requests: Annotated[StrictInt, Field(ge=0)]
    cache_eligible_requests: Annotated[StrictInt, Field(ge=0)]
    cache_hits: Annotated[StrictInt, Field(ge=0)]
    cache_hit_rate: Annotated[float, Field(ge=0, le=1)] | None
    avg_latency_ms: Annotated[float, Field(ge=0)] | None
    model_calls: Annotated[StrictInt, Field(ge=0)]
    prompt_tokens: Annotated[StrictInt, Field(ge=0)] | None
    completion_tokens: Annotated[StrictInt, Field(ge=0)] | None
    ooc_blocked_count: Annotated[StrictInt, Field(ge=0)]


class AuditDisplay(StrictModel):
    request_id: str
    revision: PositiveInt
    npc_id: NPC
    is_ooc_blocked: StrictBool
    cache_hit: StrictBool
    latency_ms: Annotated[StrictInt, Field(ge=0)]
    world_mutations: list[Mutation]
    created_at: str


class TelemetryResponse(WorldResponse):
    world_states: list[WorldState]
    npc_status_map: dict[NPC, NpcStatus]
    metrics: Metrics
    recent_audit_logs: Annotated[list[AuditDisplay], Field(max_length=10)]


class ErrorDetail(StrictModel):
    code: str
    message: str
    retryable: StrictBool


class ErrorResponse(StrictModel):
    status: Literal["error"] = "error"
    request_id: str | None
    error: ErrorDetail
