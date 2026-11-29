"""Authoritative workshop state transitions and the shared guard sightline."""
from math import sqrt

from backend.world_schemas import Bounds, Point, Visibility, WorldObject, WorldResult, WorldState

EPSILON = 1e-9


def initial_state():
    state = WorldState.model_validate({
        "player": {"x": 5.5, "y": 5.5},
        "positions": {
            "npc_blacksmith": {"x": 4.5, "y": 1.5},
            "npc_informant": {"x": 3.5, "y": 5.5},
            "npc_guard_captain": {"x": 10.5, "y": 3.5},
            "witness": {"x": 2.5, "y": 5.5},
        },
        "exit": {"x": 1.5, "y": 3.5},
        "walls": [
            {"x": 2, "y": 0, "width": 1, "height": 2},
            {"x": 6, "y": 0, "width": 1, "height": 2.5},
            {"x": 8, "y": 5, "width": 1, "height": 2},
            {"x": 0, "y": 5, "width": 1, "height": 3},
        ],
        "materials": [
            {"material_id": "wood", "name": "木板", "quantity": 5},
            {"material_id": "canvas", "name": "帆布", "quantity": 4},
            {"material_id": "rope", "name": "麻绳", "quantity": 4},
        ],
        "objects": [],
        "visibility": {"from": {"x": 10.5, "y": 3.5}, "to": {"x": 1.5, "y": 3.5}, "blocked": False, "blocker_id": None},
        "route": "NONE",
    })
    return state.model_dump(by_alias=True)


def segment_rect(start, end, box):
    """First intersection distance as a fraction of the finite segment, or None."""
    earliest, latest = 0.0, 1.0
    for axis, length in (("x", box.width), ("y", box.height)):
        origin, lower = getattr(start, axis), getattr(box, axis)
        delta = getattr(end, axis) - origin
        upper = lower + length
        if abs(delta) <= EPSILON:
            if origin < lower - EPSILON or origin > upper + EPSILON:
                return None
            continue
        first, last = sorted(((lower - origin) / delta, (upper - origin) / delta))
        earliest, latest = max(earliest, first), min(latest, last)
        if earliest > latest + EPSILON:
            return None
    return earliest


def segment_ellipse(start, end, box):
    """Quadratic against the unit circle after translating and scaling the ellipse."""
    rx, ry = box.width / 2, box.height / 2
    x, y = (start.x - box.x - rx) / rx, (start.y - box.y - ry) / ry
    dx, dy = (end.x - start.x) / rx, (end.y - start.y) / ry
    a, b, c = dx * dx + dy * dy, 2 * (x * dx + y * dy), x * x + y * y - 1
    if c <= EPSILON:
        return 0.0
    if a <= EPSILON:
        return None
    discriminant = b * b - 4 * a * c
    if discriminant < -EPSILON:
        return None
    first = (-b - sqrt(max(0.0, discriminant))) / (2 * a)
    return first if -EPSILON <= first <= 1 + EPSILON else None


def sightline(state):
    start, end = state.positions.npc_guard_captain, state.exit
    hits = []
    for index, wall in enumerate(state.walls):
        if (fraction := segment_rect(start, end, wall)) is not None:
            hits.append((fraction, f"wall-{index + 1}"))
    for item in state.objects:
        if item.location == "map" and item.blocks_sight:
            intersect = segment_ellipse if item.shape == "ellipse" else segment_rect
            if (fraction := intersect(start, end, item)) is not None:
                hits.append((fraction, item.object_id))
    blocker_id = min(hits)[1] if hits else None
    return Visibility.model_validate({"from": start, "to": end, "blocked": bool(hits), "blocker_id": blocker_id})


def blockers(state, excluding=None):
    return [*state.walls, *(item for item in state.objects if item.location == "map" and item.object_id != excluding)]


def footprints_overlap(left, right):
    # Bounding footprints reserve floor area, irrespective of optical shape.
    return (
        min(left.x + left.width, right.x + right.width) - max(left.x, right.x) > EPSILON
        and min(left.y + left.height, right.y + right.height) - max(left.y, right.y) > EPSILON
    )


def result(request, outcome, reason, fact, dialogue=None, object_id=None):
    return WorldResult(action=request.action, outcome=outcome, reason_code=reason, fact=fact, npc_dialogue=dialogue, object_id=object_id)


def craft(state, request, candidate):
    spec = candidate.item
    if spec is None:
        return result(request, "REJECTED", "NO_DESIGN", "工坊没有制作物件。", candidate.dialogue)
    inventory = {item.material_id: item for item in state.materials}
    if any(use.quantity > inventory[use.material_id].quantity for use in spec.materials):
        return result(request, "REJECTED", "INSUFFICIENT_MATERIALS", "材料不足，工坊没有制作物件。", "材料不够，换个做法吧。")
    used = {item.material_id: item.quantity for item in spec.materials}
    surface = used.get("wood", 0) + used.get("canvas", 0)
    if spec.blocks_sight and (not surface or spec.width * spec.height > 4 * surface):
        return result(request, "REJECTED", "IMPLAUSIBLE_OBJECT", "现有设计没有足够板材或织物覆盖这个面积。", "这点材料撑不起这么大的挡面，改小一些，或者多用一些木板和帆布。")
    for use in spec.materials:
        inventory[use.material_id].quantity -= use.quantity
    item = WorldObject(**spec.model_dump(), object_id=request.request_id, location="inventory", x=None, y=None)
    state.objects.append(item)
    return result(request, "APPLIED", "APPLIED", f"「{item.name}」已制作并放入物品栏。", object_id=item.object_id)


def move(state, request):
    target = Point(x=request.x, y=request.y)
    if not (0 < target.x < state.width and 0 < target.y < state.height):
        return result(request, "REJECTED", "OUT_OF_BOUNDS", "玩家目标在地图边界之外。")
    if state.player == target:
        return result(request, "NO_OP", "ALREADY_APPLIED", "玩家已经在该处。")
    if any(segment_rect(state.player, target, box) is not None for box in blockers(state)):
        return result(request, "REJECTED", "SPACE_OCCUPIED", "直线路径被场地或物件挡住，请绕行。")
    state.player = target
    return result(request, "APPLIED", "APPLIED", "玩家已移动到目标位置。")


def manipulate(state, request):
    item = next((item for item in state.objects if item.object_id == request.object_id), None)
    if item is None:
        return result(request, "REJECTED", "OBJECT_NOT_FOUND", "当前存档中找不到这个物件。")
    if request.action == "pick_up" and item.location == "inventory":
        return result(request, "NO_OP", "ALREADY_APPLIED", "物件已经在物品栏。", object_id=item.object_id)
    if request.action == "place" and item.location == "map" and (item.x, item.y) == (request.x, request.y):
        return result(request, "NO_OP", "ALREADY_APPLIED", "物件已经摆在此处。", object_id=item.object_id)
    if item.location == "map" and not item.movable:
        return result(request, "REJECTED", "OBJECT_FIXED", "这个物件摆好后无法移动。", object_id=item.object_id)
    if request.action == "pick_up":
        item.location, item.x, item.y = "inventory", None, None
        return result(request, "APPLIED", "APPLIED", f"已将「{item.name}」收回物品栏。", object_id=item.object_id)
    x, y = request.x, request.y
    if x < 0 or y < 0 or x + item.width > state.width or y + item.height > state.height:
        return result(request, "REJECTED", "OUT_OF_BOUNDS", "物件的完整范围需要留在地图内。", object_id=item.object_id)
    box = Bounds(x=x, y=y, width=item.width, height=item.height)
    points = [state.player, state.exit, *dict(state.positions).values()]
    if any(footprints_overlap(box, other) for other in blockers(state, excluding=item.object_id)) or any(
        segment_rect(point, point, box) is not None for point in points
    ):
        return result(request, "REJECTED", "SPACE_OCCUPIED", "物件的占地与现有物件、墙体、角色或出口重叠。", object_id=item.object_id)
    item.location, item.x, item.y = "map", x, y
    return result(request, "APPLIED", "APPLIED", f"已摆放「{item.name}」。", object_id=item.object_id)


def talk(state, request, candidate):
    if candidate.is_ooc_attempt:
        return result(request, "REJECTED", "OOC_BLOCKED", "角色没有执行越界的要求。", "我只谈眼下这件事。")
    if candidate.action is None:
        return result(request, "CHAT", "NO_ACTION", "角色没有发起护送，证人仍在后房。", candidate.dialogue)
    if not state.visibility.blocked:
        return result(request, "REJECTED", "GUARD_CAN_SEE", "雷恩仍看得见后巷出口，薇拉没有移动证人。", "出口还在雷恩眼皮底下，这时候不能走。")
    state.positions.npc_informant = state.exit
    state.positions.witness = state.exit
    state.route = "BACK_ALLEY"
    return result(request, "APPLIED", "APPLIED", "雷恩的视线被挡住。薇拉已从后巷将证人带到出口，营救成功。", "走，就趁现在。")


def resolve(value, request, candidate):
    state = WorldState.model_validate(value)
    state.visibility = sightline(state)
    if request.action == "craft":
        outcome = craft(state, request, candidate)
    elif request.action == "move_player":
        outcome = move(state, request)
    elif request.action in ("place", "pick_up"):
        outcome = manipulate(state, request)
    else:
        outcome = talk(state, request, candidate)
    state.visibility = sightline(state)
    status = "WON" if state.route == "BACK_ALLEY" else "ACTIVE"
    return state.model_dump(by_alias=True), status, outcome.model_dump()
