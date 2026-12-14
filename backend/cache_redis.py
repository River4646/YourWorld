"""Best-effort recent dialogue mirror; RDS owns correctness."""
import json
import logging

import redis

from backend.config import settings

client = redis.Redis.from_url(settings().redis_url.get_secret_value(), socket_connect_timeout=0.5, socket_timeout=0.5, decode_responses=True)
logger = logging.getLogger("yourworld")


def keys(world_id, epoch, npc_id):
    suffix = f"{world_id}:{epoch}:{npc_id}"
    return f"cw:session:window:{suffix}", f"cw:session:window-meta:{suffix}"


def window_matches(meta, size, last_revision):
    if last_revision == 0 and not meta and size == 0:
        return True
    count = int(meta.get("turn_count", -1))
    return (meta.get("available") == "1" and int(meta.get("high_water_revision", -1)) == last_revision
            and 1 <= count <= 6 and size == 2 * count)


def available(world_id, epoch, npc_id, last_revision):
    try:
        window_key, meta_key = keys(world_id, epoch, npc_id)
        with client.pipeline(transaction=True) as pipe:
            meta, size = pipe.hgetall(meta_key).llen(window_key).execute()
        return window_matches(meta, size, last_revision)
    except (redis.RedisError, ValueError):
        return False


def recent_dialogue(world_id, epoch, npc_id, last_revision):
    try:
        window_key, meta_key = keys(world_id, epoch, npc_id)
        with client.pipeline(transaction=True) as pipe:
            meta, entries = pipe.hgetall(meta_key).lrange(window_key, 0, -1).execute()
        if not window_matches(meta, len(entries), last_revision):
            return None
        messages = [json.loads(entry) for entry in entries]
        expected_roles = ("user", "assistant")
        for index, message in enumerate(messages):
            if not isinstance(message, dict) or message.get("role") != expected_roles[index % 2] or not isinstance(message.get("content"), str):
                return None
        return [
            {"question": messages[index]["content"], "answer": messages[index + 1]["content"]}
            for index in range(0, len(messages), 2)
        ]
    except (redis.RedisError, ValueError):
        return None


PUBLISH = """
local old = tonumber(redis.call('HGET', KEYS[2], 'high_water_revision') or '-1')
local current = tonumber(ARGV[1])
local previous = tonumber(ARGV[2])
if old >= current then return 0 end
local rebuilding = redis.call('HGET', KEYS[2], 'rebuilding') or '0'
local count = tonumber(redis.call('HGET', KEYS[2], 'turn_count') or '0')
if old ~= previous and not (previous == 0 and old == -1) then
  redis.call('DEL', KEYS[1]); count = 0; rebuilding = '1'
end
redis.call('RPUSH', KEYS[1], ARGV[3], ARGV[4])
redis.call('LTRIM', KEYS[1], -12, -1)
count = math.min(6, count + 1)
local usable = '1'
if rebuilding == '1' and count < 6 then usable = '0' else rebuilding = '0' end
redis.call('HSET', KEYS[2], 'high_water_revision', current, 'available', usable, 'rebuilding', rebuilding, 'turn_count', count)
redis.call('EXPIRE', KEYS[1], 1800); redis.call('EXPIRE', KEYS[2], 1800)
return 1
"""


def publish(request, response, previous):
    if response["is_ooc_blocked"]:
        return
    try:
        window_key, meta_key = keys(request.world_id, request.epoch, request.npc_id)
        revision = response["revision"]
        client.eval(PUBLISH, 2, window_key, meta_key, revision, previous, json.dumps({"role": "user", "content": request.player_input, "revision": revision}, ensure_ascii=False), json.dumps({"role": "assistant", "content": response["npc_dialogue"], "revision": revision}, ensure_ascii=False))
    except redis.RedisError:
        logger.warning(json.dumps({"event": "window_unavailable", "world_id": request.world_id, "epoch": request.epoch, "request_id": request.request_id}))
