"""Isolated rescue protocol; the original NPC output schema stays unchanged."""
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StrictBool, StrictInt, field_validator

from backend.schemas import NPC, StrictModel

RescueAction = Literal["vouch_for_witness", "go_to_guard", "create_diversion", "escort_back_alley", "escort_front_gate", "return_to_post"]
Place = Literal["forge", "lobby", "gate_post", "back_room", "back_alley", "safe_front", "safe_alley"]
Status = Literal["ACTIVE", "WON", "LOST"]


class CreateRescue(StrictModel):
    game_id: str
    player_id: Literal["player_demo_01"]

    @field_validator("game_id")
    @classmethod
    def uuid_string(cls, value):
        return str(UUID(value))


class RescueTurn(CreateRescue):
    request_id: str
    expected_revision: Annotated[StrictInt, Field(ge=0, le=3)]
    npc_id: NPC
    player_input: Annotated[str, Field(min_length=1, max_length=1000)]

    @field_validator("request_id")
    @classmethod
    def request_uuid(cls, value):
        return str(UUID(value))

    @field_validator("player_input")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError("Empty input")
        return value


class RescueProposal(StrictModel):
    action: RescueAction


class RescueCandidate(StrictModel):
    schema_version: Literal["rescue_v1"]
    decision_summary: Annotated[str, Field(min_length=1, max_length=160)]
    npc_dialogue: Annotated[str, Field(min_length=1, max_length=600)]
    is_ooc_attempt: StrictBool
    proposed_actions: Annotated[list[RescueProposal], Field(max_length=1)]


class Positions(StrictModel):
    npc_blacksmith: Place
    npc_informant: Place
    npc_guard_captain: Place
    witness: Place


class RescueEvent(StrictModel):
    event_id: str
    turn: Annotated[StrictInt, Field(ge=1, le=3)]
    kind: Literal["GUARANTEE_DELIVERED", "BLACKSMITH_VISITED_GUARD", "GUARD_DIVERTED", "GUARD_RETURNED", "FRONT_RESCUED", "ALLEY_RESCUED", "CURFEW"]
    actor: NPC | Literal["SYSTEM"]
    heard_by: list[NPC]
    text: Annotated[str, Field(min_length=1, max_length=300)]


class RescueState(StrictModel):
    guarantee_delivered: StrictBool
    positions: Positions
    route: Literal["NONE", "FRONT_GATE", "BACK_ALLEY"]
    events: Annotated[list[RescueEvent], Field(max_length=6)]


class ProviderMetadata(StrictModel):
    mode: Literal["stub", "maas"]
    provider: str
    model: str
    request_ids: list[str]
    model_calls: Annotated[StrictInt, Field(ge=0)]
    prompt_tokens: Annotated[StrictInt, Field(ge=0)] | None
    completion_tokens: Annotated[StrictInt, Field(ge=0)] | None
    prompt_version: Literal["rescue_prompt_v1", "rescue_prompt_v2"] = "rescue_prompt_v1"
    rule_version: Literal["rescue_rule_v1", "rescue_rule_v2"] = "rescue_rule_v1"


class RescueResult(StrictModel):
    action: RescueAction | None
    outcome: Literal["APPLIED", "NO_OP", "REJECTED", "CHAT"]
    reason_code: Literal["APPLIED", "ALREADY_APPLIED", "GUARANTEE_REQUIRED", "GUARD_WATCHING", "OOC_BLOCKED", "NO_ACTION"]
    fact: Annotated[str, Field(min_length=1, max_length=400)]


class RescueHistory(StrictModel):
    request_id: str
    revision: Annotated[StrictInt, Field(ge=1, le=3)]
    npc_id: NPC
    player_input: str
    npc_dialogue: str
    result: RescueResult
    provider: ProviderMetadata


class RescueGameResponse(StrictModel):
    status: Literal["success"] = "success"
    game_id: str
    player_id: Literal["player_demo_01"]
    revision: Annotated[StrictInt, Field(ge=0, le=3)]
    turns_used: Annotated[StrictInt, Field(ge=0, le=3)]
    turns_remaining: Annotated[StrictInt, Field(ge=0, le=3)]
    game_status: Status
    state: RescueState
    history: Annotated[list[RescueHistory], Field(max_length=3)]


class RescueTurnResponse(RescueGameResponse):
    request_id: str
    npc_id: NPC
    npc_dialogue: str
    result: RescueResult
    provider: ProviderMetadata


class RescueConfigResponse(StrictModel):
    mode: Literal["stub", "maas"]
    label: str
    model: str
    scenario_version: Literal["rescue_v1"] = "rescue_v1"
    max_turns: Literal[3] = 3
