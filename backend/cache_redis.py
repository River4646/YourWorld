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


def available(world_id, epoch, npc_id, last_revision):
    try:
        window_key, meta_key = keys(world_id, epoch, npc_id)
        with client.pipeline(transaction=True) as pipe:
            meta, size = pipe.hgetall(meta_key).llen(window_key).execute()
        if last_revision == 0 and not meta and size == 0:
            return True
        return meta.get("available") == "1" and int(meta.get("high_water_revision", -1)) == last_revision and size == 2 * int(meta.get("turn_count", -1))
    except (redis.RedisError, ValueError):
        return False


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
