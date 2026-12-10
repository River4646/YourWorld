"""Open workshop and rescue protocol, independent from the original rescue game."""
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, FiniteFloat, StrictBool, StrictInt, StringConstraints, field_validator, model_validator

from backend.schemas import NPC, StrictModel

Player = Annotated[str, StringConstraints(pattern=r"^player_[a-z0-9][a-z0-9_-]{0,55}$", max_length=63)]
Mode = Literal["rules", "maas"]
Status = Literal["ACTIVE", "WON"]
Action = Literal["craft", "move_player", "place", "pick_up", "talk"]
Shape = Literal["rect", "ellipse"]
MaterialID = Literal["wood", "canvas", "rope"]
Count = Annotated[StrictInt, Field(ge=0)]
Dimension = Annotated[FiniteFloat, Field(ge=0.5, le=4)]
InputText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
Dialogue = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]


class WorldGameKey(StrictModel):
    game_id: str
    player_id: Player

    @field_validator("game_id")
    @classmethod
    def uuid_string(cls, value):
        return str(UUID(value))


class ActionRequest(WorldGameKey):
    request_id: str
    expected_revision: Count

    @field_validator("request_id")
    @classmethod
    def request_uuid(cls, value):
        return str(UUID(value))


class CraftRequest(ActionRequest):
    action: Literal["craft"]
    player_input: InputText


class Point(StrictModel):
    x: FiniteFloat
    y: FiniteFloat


class MoveRequest(ActionRequest, Point):
    action: Literal["move_player"]


class ObjectRequest(ActionRequest):
    object_id: str

    @field_validator("object_id")
    @classmethod
    def object_uuid(cls, value):
        return str(UUID(value))


class PlaceRequest(ObjectRequest, Point):
    action: Literal["place"]


class PickUpRequest(ObjectRequest):
    action: Literal["pick_up"]


class TalkRequest(ActionRequest):
    action: Literal["talk"]
    npc_id: NPC
    player_input: InputText


WorldAction = Annotated[CraftRequest | MoveRequest | PlaceRequest | PickUpRequest | TalkRequest, Field(discriminator="action")]


class Bounds(Point):
    width: Annotated[FiniteFloat, Field(gt=0)]
    height: Annotated[FiniteFloat, Field(gt=0)]


class Material(StrictModel):
    material_id: MaterialID
    name: str
    quantity: Count


class MaterialUse(StrictModel):
    material_id: MaterialID
    quantity: Annotated[StrictInt, Field(ge=1, le=20)]


class ObjectSpec(StrictModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    materials: Annotated[list[MaterialUse], Field(min_length=1, max_length=3)]
    shape: Shape
    width: Dimension
    height: Dimension
    movable: StrictBool
    blocks_sight: StrictBool

    @field_validator("materials")
    @classmethod
    def unique_materials(cls, materials):
        if len({item.material_id for item in materials}) != len(materials):
            raise ValueError("Use one entry per material")
        return materials


class WorldObject(ObjectSpec):
    object_id: str
    location: Literal["inventory", "map"]
    x: FiniteFloat | None
    y: FiniteFloat | None

    @model_validator(mode="after")
    def check_location(self):
        if self.location == "map" and (self.x is None or self.y is None):
            raise ValueError("Placed object needs both coordinates")
        if self.location == "inventory" and (self.x is not None or self.y is not None):
            raise ValueError("Inventory object cannot have map coordinates")
        return self


class WorldPositions(StrictModel):
    npc_blacksmith: Point
    npc_informant: Point
    npc_guard_captain: Point
    witness: Point


class Visibility(StrictModel):
    origin: Point = Field(alias="from")
    to: Point
    blocked: StrictBool
    blocker_id: str | None


class WorldState(StrictModel):
    width: Literal[12] = 12
    height: Literal[8] = 8
    player: Point
    positions: WorldPositions
    exit: Point
    walls: list[Bounds]
    materials: list[Material]
    objects: list[WorldObject]
    visibility: Visibility
    route: Literal["NONE", "BACK_ALLEY"]


class CraftCandidate(StrictModel):
    schema_version: Literal["world_v1"]
    dialogue: Dialogue
    item: ObjectSpec | None


class TalkCandidate(StrictModel):
    schema_version: Literal["world_v1"]
    dialogue: Dialogue
    action: Literal["escort_back_alley"] | None
    is_ooc_attempt: StrictBool


class WorldProvider(StrictModel):
    mode: Mode
    provider: str
    model: str
    request_ids: list[str]
    model_calls: Count
    prompt_tokens: Count | None
    completion_tokens: Count | None
    prompt_version: Literal["world_prompt_v1"] = "world_prompt_v1"
    rule_version: Literal["world_rule_v1"] = "world_rule_v1"


class WorldResult(StrictModel):
    action: Action
    outcome: Literal["APPLIED", "NO_OP", "REJECTED", "CHAT"]
    reason_code: Literal[
        "APPLIED", "ALREADY_APPLIED", "SPACE_OCCUPIED", "OUT_OF_BOUNDS",
        "OBJECT_FIXED", "OBJECT_NOT_FOUND", "INSUFFICIENT_MATERIALS",
        "IMPLAUSIBLE_OBJECT", "NO_DESIGN", "NO_ACTION", "GUARD_CAN_SEE",
        "OOC_BLOCKED",
    ]
    fact: str
    npc_dialogue: str | None
    object_id: str | None


class WorldHistory(StrictModel):
    request_id: str
    revision: Annotated[StrictInt, Field(ge=1)]
    action: Action
    player_input: str | None
    npc_id: NPC | None
    result: WorldResult
    provider: WorldProvider | None


class WorldGameResponse(WorldGameKey):
    status: Literal["success"] = "success"
    mode: Mode
    revision: Count
    game_status: Status
    state: WorldState
    history: list[WorldHistory]


class WorldActionResponse(WorldGameResponse):
    request_id: str
    result: WorldResult
    provider: WorldProvider | None


class WorldConfig(StrictModel):
    mode: Mode
    label: str
    model: str
    scenario_version: Literal["world_v1"] = "world_v1"
