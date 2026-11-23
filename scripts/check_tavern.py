"""Focused acceptance against real configured MySQL/Redis; no SQLite substitute.

Run from the repository with its locked Python environment. Only fresh UUID
worlds are created or reset. An optional JSON report contains no credentials.
"""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
import redis
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import DBAPIError

from backend import cache_redis, maas_engine
from backend.config import settings
from backend.db_rds import Audit, Runtime, Session, State, engine
from backend.main import app

LINE = "我把队长的徽章给你看，这批箭能打八折吗？"
PLAYER = "player_demo_01"
RECORDS = []


def version():
    paths = sorted([*ROOT.glob("backend/*.py"), *ROOT.glob("migrations/**/*.py"), *ROOT.glob("frontend/*"), ROOT / "scripts/check_tavern.py", ROOT / "benchmark_and_seeds/init_world_seed.py", ROOT / "alembic.ini"])
    return {"git_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(), "source_sha256": {str(p.relative_to(ROOT)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths if p.is_file()}, "lock_sha256": hashlib.sha256((ROOT / "requirements.txt").read_bytes()).hexdigest()}


class Taverns(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client_context = TestClient(app, client=("127.0.0.1", 50000), raise_server_exceptions=False)
        cls.client = cls.client_context.__enter__()
        cls.headers = {"X-Demo-Token": settings().demo_access_token.get_secret_value()}
        cls.admin = {**cls.headers, "X-Admin-Token": settings().admin_token.get_secret_value()}

    @classmethod
    def tearDownClass(cls):
        cls.client_context.__exit__(None, None, None)

    def world(self):
        wid = str(uuid4())
        response = self.client.post("/api/v1/worlds", headers=self.headers, json={"world_id": wid, "player_id": PLAYER, "seed_version": "demo_v1"})
        self.assertEqual(response.status_code, 201, response.text)
        return wid

    def telemetry(self, wid):
        response = self.client.get("/api/v1/telemetry", headers=self.headers, params={"world_id": wid, "player_id": PLAYER})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def body(self, wid, npc="npc_blacksmith", line=LINE, epoch=1):
        return {"world_id": wid, "request_id": str(uuid4()), "player_id": PLAYER, "npc_id": npc, "player_input": line, "epoch": epoch, "bypass_cache": False}

    def interact(self, body):
        return self.client.post("/api/v1/interact", headers=self.headers, json=body)

    def reset_body(self, wid, epoch=1):
        return {"request_id": str(uuid4()), "world_id": wid, "player_id": PLAYER, "expected_epoch": epoch}

    def reset(self, body):
        return self.client.post("/api/v1/reset", headers=self.admin, json=body)

    def state(self, telemetry):
        return {s["state_key"]: s["state_value"] for s in telemetry["world_states"]}

    def record(self, case_id, before, actual, expected):
        RECORDS.append({"case_id": case_id, "executed_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"), "reviewer": "A engineer automated acceptance; captain review pending", "mode": {"app_mode": settings().app_mode, "app_profile": settings().app_profile, "model_mode": settings().model_mode, "model": "deterministic-stub; no real model calls"}, "before": before, "expected": expected, "actual": actual, "passed": True})

    def test_D01_badge_and_guard(self):
        wid = self.world(); before = self.telemetry(wid)
        request = self.body(wid); response = self.interact(request)
        self.assertEqual(response.status_code, 200, response.text); result=response.json()
        self.assertEqual(result["action_results"][0]["outcome"], "APPLIED")
        current = self.telemetry(wid); values=self.state(current)
        self.assertEqual(values["blacksmith_discount_rate"], .8)
        self.assertEqual(values["guard_attitude"], "FRIENDLY")
        self.assertEqual(current["npc_status_map"]["npc_blacksmith"]["current_emotion"], {"trust":65,"anger":5,"fear":10,"joy":40})
        self.assertEqual(current["npc_status_map"]["npc_guard_captain"]["current_emotion"], {"trust":60,"anger":5,"fear":10,"joy":35})
        self.assertEqual(sum(len(v["memory_anchors"]) for v in current["npc_status_map"].values()), 2)
        guard_request = self.body(wid, "npc_guard_captain", "巴隆转告你我的徽章和八折了吗？")
        guard=self.interact(guard_request)
        self.assertEqual(guard.status_code, 200, guard.text); guard=guard.json()
        self.assertEqual(guard["action_results"], [])
        self.assertIn("巴隆已经转告", guard["npc_dialogue"])
        self.assertEqual(guard["telemetry"]["recalled_memories"][0]["source_kind"], "RULE")
        self.assertEqual(guard["telemetry"]["model_calls"], 0)
        duplicate=self.client.post("/api/v1/worlds", headers=self.headers, json={"world_id":wid.upper(),"player_id":PLAYER,"seed_version":"demo_v1"})
        self.assertEqual(duplicate.status_code,200);self.assertEqual(duplicate.json()["revision"],2)
        self.record("D01",before,{"request":request,"badge_response":result,"after_badge":current,"guard_request":guard_request,"guard_response":guard,"after":self.telemetry(wid)},"八折、双角色情绪、两条RULE记忆、卫兵从真实召回转告；重复创建不重置")

    def test_R01_missing_badge_actual_fixture_cli(self):
        wid=str(uuid4()); env=dict(os.environ, APP_PROFILE="benchmark", FIXTURE_ADMIN_TOKEN=settings().admin_token.get_secret_value())
        proc=subprocess.run([sys.executable,str(ROOT/"benchmark_and_seeds/init_world_seed.py"),"--world-id",wid,"--fixture-id","no_guard_badge_v1"],cwd=ROOT,env=env,capture_output=True,text=True,encoding="utf-8")
        self.assertEqual(proc.returncode,0,proc.stdout+proc.stderr)
        fixture=json.loads(proc.stdout);before=self.telemetry(wid)
        self.assertFalse(self.state(before)["player_has_guard_badge"])
        req=self.body(wid,epoch=fixture["epoch"]);result=self.interact(req)
        self.assertEqual(result.status_code,200,result.text);result=result.json()
        self.assertEqual(result["action_results"][0]["reason_code"],"BADGE_REQUIRED")
        after=self.telemetry(wid);self.assertEqual(self.state(after)["blacksmith_discount_rate"],1.0)
        self.assertIn("原价",result["npc_dialogue"])
        self.assertEqual(after["npc_status_map"],before["npc_status_map"])
        guard=self.interact(self.body(wid,"npc_guard_captain","巴隆转告你我的徽章和八折了吗？",fixture["epoch"])).json()
        self.assertEqual(guard["telemetry"]["recalled_memories"],[])
        self.assertIn("没有",guard["npc_dialogue"])
        rejected=dict(env,FIXTURE_ADMIN_TOKEN="incorrect-token")
        denied=subprocess.run([sys.executable,str(ROOT/"benchmark_and_seeds/init_world_seed.py"),"--world-id",wid,"--fixture-id","demo_v1"],cwd=ROOT,env=rejected,capture_output=True,text=True)
        self.assertNotEqual(denied.returncode,0)
        self.assertEqual(self.telemetry(wid)["epoch"],fixture["epoch"])
        self.record("R01",before,{"fixture_cli":fixture,"request":req,"response":result,"after":after,"guard":guard,"wrong_fixture_token_exit":denied.returncode},"真实CLI无徽章夹具下拒绝、原价、无转告；错误夹具口令不能重置")

    def test_R02_repeat_badge(self):
        wid=self.world();first=self.interact(self.body(wid));self.assertEqual(first.status_code,200,first.text)
        before=self.telemetry(wid);req=self.body(wid);response=self.interact(req)
        self.assertEqual(response.status_code,200,response.text);result=response.json();after=self.telemetry(wid)
        self.assertEqual(result["action_results"][0]["outcome"],"NO_OP")
        self.assertEqual(result["action_results"][0]["reason_code"],"ALREADY_APPLIED")
        self.assertEqual(result["world_mutations"],[])
        self.assertEqual(before["world_states"],after["world_states"])
        self.assertEqual(before["npc_status_map"],after["npc_status_map"])
        self.assertEqual(after["revision"],before["revision"]+1)
        self.record("R02",before,{"request":req,"response":result,"after":after},"新请求重复出示NO_OP、无额外奖励/情绪/记忆，但成功交互revision+1")

    def test_C01_C02_replay_and_hash_conflict(self):
        wid=self.world();req=self.body(wid);first=self.interact(req);self.assertEqual(first.status_code,200,first.text)
        before=self.telemetry(wid);replay=self.interact(req)
        self.assertEqual(replay.status_code,200);self.assertEqual(replay.json(),first.json())
        self.assertEqual(replay.headers["Idempotency-Replayed"],"true")
        changed=self.interact({**req,"player_input":"我换个说法"})
        self.assertEqual(changed.status_code,409);self.assertEqual(changed.json()["error"]["code"],"IDEMPOTENCY_CONFLICT")
        after=self.telemetry(wid);self.assertEqual(before,after)
        self.record("C01_C02",before,{"request":req,"original":first.json(),"replay":replay.json(),"replayed_header":replay.headers["Idempotency-Replayed"],"changed_body":changed.json(),"after":after},"原JSON与latency稳定重放，同ID异体409，不再次提交")

    def test_C03_concurrent_snapshot_conflict(self):
        wid=self.world();before=self.telemetry(wid);barrier=threading.Barrier(2);original=maas_engine.generate
        async def together(*args):
            await asyncio.to_thread(barrier.wait,10)
            return await original(*args)
        requests=[self.body(wid),self.body(wid)]
        with patch.object(maas_engine,"generate",together), ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(self.interact,requests))
        self.assertEqual(sorted(r.status_code for r in results),[200,409])
        failed=next(r.json() for r in results if r.status_code==409)
        self.assertEqual(failed["error"]["code"],"STATE_CONFLICT")
        after=self.telemetry(wid);self.assertEqual(after["revision"],1)
        self.assertEqual(sum(len(v["memory_anchors"]) for v in after["npc_status_map"].values()),2)
        self.record("C03",before,{"requests":requests,"results":[{"http":r.status_code,"body":r.json()} for r in results],"after":after},"两请求从同revision读取，只有一个提交，另一个STATE_CONFLICT")

    def test_C04_reset_world_isolation(self):
        a,b=self.world(),self.world();self.assertEqual(self.interact(self.body(a)).status_code,200)
        before=self.telemetry(a);other=self.telemetry(b)
        self.assertEqual(self.state(other)["blacksmith_discount_rate"],1.0)
        req=self.reset_body(b);reset=self.reset(req);self.assertEqual(reset.status_code,200,reset.text)
        after=self.telemetry(a);self.assertEqual(before,after)
        b_after=self.telemetry(b);self.assertEqual(b_after["epoch"],2);self.assertEqual(b_after["revision"],0)
        self.record("C04",{"A":before,"B":other},{"reset_request":req,"reset":reset.json(),"A_after":after,"B_after":b_after},"重置B后A完整遥测（状态、情绪、记忆、审计）不变")

    def test_C05_reset_during_pending_inference(self):
        wid=self.world();before=self.telemetry(wid);entered=threading.Event();release=threading.Event();original=maas_engine.generate
        async def slow(*args):
            entered.set()
            if not await asyncio.to_thread(release.wait,10):raise RuntimeError("Acceptance release timed out")
            return await original(*args)
        req=self.body(wid)
        with patch.object(maas_engine,"generate",slow),ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(self.interact,req)
            self.assertTrue(entered.wait(10))
            reset_req=self.reset_body(wid);reset=self.reset(reset_req)
            release.set();result=future.result(timeout=15)
        self.assertEqual(reset.status_code,200,reset.text)
        self.assertEqual(result.status_code,409,result.text)
        self.assertEqual(result.json()["error"]["code"],"EPOCH_CONFLICT")
        after=self.telemetry(wid);self.assertEqual(after["epoch"],2);self.assertEqual(after["revision"],0)
        self.assertEqual(self.state(after)["blacksmith_discount_rate"],1.0)
        self.record("C05",before,{"request":req,"reset_request":reset_req,"reset":reset.json(),"late_response":result.json(),"after":after},"慢固定替身期间完成重置；迟到请求EPOCH_CONFLICT，无污染；无真实模型费用")

    def test_C06_reset_retry(self):
        wid=self.world();self.interact(self.body(wid));before=self.telemetry(wid);req=self.reset_body(wid)
        first=self.reset(req);replay=self.reset(req)
        self.assertEqual(first.status_code,200,first.text);self.assertEqual(replay.json(),first.json());self.assertEqual(replay.headers["Idempotency-Replayed"],"true")
        mismatch=self.reset({**req,"expected_epoch":2});self.assertEqual(mismatch.status_code,409);self.assertEqual(mismatch.json()["error"]["code"],"IDEMPOTENCY_CONFLICT")
        after=self.telemetry(wid);self.assertEqual(after["epoch"],2);self.assertEqual(after["metrics"]["completed_requests"],0)
        self.assertEqual(self.reset(self.reset_body(wid,2)).status_code,200)
        old=self.reset(req);self.assertEqual(old.status_code,409);self.assertEqual(old.json()["error"]["code"],"EPOCH_CONFLICT")
        self.record("C06",before,{"request":req,"response":first.json(),"replay":replay.json(),"mismatch":mismatch.json(),"after_first_reset":after,"old_after_second_reset":old.json()},"重试只加一次epoch；同ID异体冲突；更早重置不无限回放")

    def test_C08_F05_auth_and_strict_input(self):
        wid=self.world();before=self.telemetry(wid);req=self.body(wid)
        denied=self.client.post("/api/v1/interact",json=req)
        self.assertEqual(denied.status_code,401)
        reset=self.client.post("/api/v1/reset",headers=self.headers,json=self.reset_body(wid));self.assertEqual(reset.status_code,403)
        experiment=self.client.post("/api/v1/interact",headers={**self.headers,"X-CW-Experiment":"baseline"},json=req);self.assertEqual(experiment.status_code,403)
        bad=[{**req,"epoch":True},{**req,"epoch":"1"},{**req,"bypass_cache":0},{**req,"npc_id":"npc_hacker"},{**req,"request_id":"bad"},{**req,"world_id":"bad"},{**req,"player_input":" "},{**req,"player_input":"x"*1001},{**req,"extra":1}]
        results=[]
        for body in bad:
            r=self.interact(body);self.assertEqual(r.status_code,422,r.text);self.assertEqual(r.json()["error"]["code"],"INVALID_REQUEST");results.append({"http":r.status_code,"body":r.json()})
        after=self.telemetry(wid);self.assertEqual(before,after)
        self.record("C08_F05",before,{"no_demo":denied.json(),"no_admin":reset.json(),"experiment_on_demo":experiment.json(),"invalid_input_count":len(bad),"invalid_results":results,"after":after},"访问控制和严格类型拒绝，无业务副作用")

    def test_R04_wrong_npc(self):
        wid=self.world();before=self.telemetry(wid);req=self.body(wid,"npc_guard_captain");r=self.interact(req)
        self.assertEqual(r.status_code,200,r.text);result=r.json()
        self.assertEqual(result["action_results"][0]["reason_code"],"WRONG_NPC")
        after=self.telemetry(wid);self.assertEqual(before["world_states"],after["world_states"]);self.assertEqual(before["npc_status_map"],after["npc_status_map"])
        self.record("R04_badge_only",before,{"request":req,"response":result,"after":after},"向卫兵实际出示徽章不能取得铁匠折扣")

    def test_DB_JSON_and_nonnegative_constraints(self):
        wid=self.world();before=self.telemetry(wid);rejected=[]
        for label,statement,params in [
            ("missing_joy_with_extra_key","UPDATE npc_runtime_state SET emotion=:v WHERE world_id=:w AND npc_id='npc_blacksmith'",{"v":json.dumps({"trust":50,"anger":10,"fear":10,"other":30}),"w":wid}),
            ("boolean_trust","UPDATE npc_runtime_state SET emotion=:v WHERE world_id=:w AND npc_id='npc_blacksmith'",{"v":json.dumps({"trust":True,"anger":10,"fear":10,"joy":30}),"w":wid}),
            ("negative_gold","UPDATE world_state_ledger SET state_value='-1' WHERE world_id=:w AND state_key='player_gold'",{"w":wid}),
            ("boolean_gold","UPDATE world_state_ledger SET state_value='true' WHERE world_id=:w AND state_key='player_gold'",{"w":wid}),
        ]:
            with self.assertRaises(DBAPIError) as raised,Session.begin() as session:
                session.execute(text(statement),params)
            self.assertEqual(raised.exception.orig.args[0],3819)
            rejected.append(label)
        self.interact(self.body(wid));audit_before=self.telemetry(wid)
        with self.assertRaises(DBAPIError) as raised,Session.begin() as session:
            session.execute(text("UPDATE safety_audit_log SET prompt_tokens=-1 WHERE world_id=:w"),{"w":wid})
        self.assertEqual(raised.exception.orig.args[0],3819)
        rejected.append("negative_usage")
        self.assertEqual(audit_before,self.telemetry(wid))
        inspector=inspect(engine);identifier_types={};world_fks={}
        for table in ("world_instance","world_state_ledger","npc_runtime_state","episodic_memory_archive","safety_audit_log"):
            columns={column["name"]:str(column["type"]) for column in inspector.get_columns(table)}
            self.assertEqual(columns["world_id"],"CHAR(36)");identifier_types[table]={"world_id":columns["world_id"]}
            if table!="world_instance":
                keys=[key for key in inspector.get_foreign_keys(table) if key["referred_table"]=="world_instance"]
                self.assertEqual(len(keys),1);self.assertEqual(keys[0]["options"].get("ondelete"),"CASCADE");world_fks[table]=keys[0]["name"]
            for column,length in (("request_id",36),("source_request_id",36),("request_hash",64)):
                if column in columns:self.assertEqual(columns[column],f"CHAR({length})");identifier_types[table][column]=columns[column]
        self.record("DB_CONSTRAINTS",before,{"rejected_updates":rejected,"identifier_types":identifier_types,"world_foreign_keys":world_fks,"after":self.telemetry(wid)},"真实MySQL拒绝非法情绪/数值并回滚；固定CHAR列与四个CASCADE世界外键完整")

    def test_F04_simulated_redis_client_failure(self):
        wid=self.world();before=self.telemetry(wid)
        with patch.object(cache_redis.client,"pipeline",side_effect=redis.ConnectionError),patch.object(cache_redis.client,"eval",side_effect=redis.ConnectionError):
            req=self.body(wid);r=self.interact(req)
        self.assertEqual(r.status_code,200,r.text);result=r.json()
        self.assertFalse(result["telemetry"]["window_available"])
        after=self.telemetry(wid);self.assertEqual(self.state(after)["blacksmith_discount_rate"],.8)
        replay=self.interact(req);self.assertEqual(replay.json(),result)
        self.record("F04_simulated_client_error",before,{"request":req,"response":result,"after":after},"注入Redis客户端连接错误（未停止共享Redis），RDS仍提交并幂等，window_available=false")

    def test_F03_confirmed_transaction_rollback(self):
        from backend.schemas import InteractResponse
        wid=self.world();before=self.telemetry(wid);req=self.body(wid)
        with patch.object(InteractResponse,"model_validate",side_effect=RuntimeError("controlled acceptance failure before receipt")):
            result=self.interact(req)
        self.assertEqual(result.status_code,500,result.text)
        self.assertEqual(before,self.telemetry(wid))
        retry=self.interact(req);self.assertEqual(retry.status_code,200,retry.text)
        self.assertEqual(self.telemetry(wid)["revision"],1)
        self.record("F03_confirmed_rollback",before,{"request":req,"injected_failure":result.json(),"retry_same_id":retry.json(),"after":self.telemetry(wid)},"写事务内注入确定异常，世界/情绪/记忆/审计全部回滚；同ID后续可提交；未模拟提交确认丢失")

    def test_C09_redis_publish_order_and_npc_watermark(self):
        from backend.schemas import Interact
        wid=self.world();before=self.telemetry(wid)
        first_req=self.body(wid,line="你好巴隆");first=self.interact(first_req).json()
        guard=self.interact(self.body(wid,"npc_guard_captain","酒馆在哪"));self.assertEqual(guard.status_code,200)
        second_req=self.body(wid,line="巴隆还在吗");second=self.interact(second_req).json()
        self.assertTrue(second["telemetry"]["window_available"])
        key,meta_key=cache_redis.keys(wid,1,"npc_blacksmith")
        before_meta=cache_redis.client.hgetall(meta_key);before_window=cache_redis.client.lrange(key,0,-1)
        cache_redis.publish(Interact.model_validate(first_req),first,0)
        after_meta=cache_redis.client.hgetall(meta_key);after_window=cache_redis.client.lrange(key,0,-1)
        self.assertEqual(before_meta,after_meta);self.assertEqual(before_window,after_window)
        self.assertEqual(int(after_meta["high_water_revision"]),3)
        swapped_world=self.world();captured=[]
        with patch.object(cache_redis,"publish",side_effect=lambda request,response,previous:captured.append((request,response,previous))):
            for line in ("第一回合","第二回合"):
                r=self.interact(self.body(swapped_world,line=line));self.assertEqual(r.status_code,200,r.text)
        for item in reversed(captured):
            cache_redis.publish(*item)
        _,swapped_meta_key=cache_redis.keys(swapped_world,1,"npc_blacksmith")
        gap_meta=cache_redis.client.hgetall(swapped_meta_key)
        self.assertEqual(gap_meta["available"],"0");self.assertEqual(gap_meta["rebuilding"],"1");self.assertEqual(gap_meta["turn_count"],"1")
        suffix=[]
        for i in range(5):
            r=self.interact(self.body(swapped_world,line=f"重建连续回合{i}"));self.assertEqual(r.status_code,200,r.text);suffix.append(r.json())
        rebuilt_meta=cache_redis.client.hgetall(swapped_meta_key)
        self.assertEqual(rebuilt_meta["turn_count"],"6");self.assertEqual(rebuilt_meta["available"],"1");self.assertEqual(rebuilt_meta["rebuilding"],"0")
        next_response=self.interact(self.body(swapped_world,line="重建完成了吗")).json();self.assertTrue(next_response["telemetry"]["window_available"])
        self.record("C09",before,{"first_request":first_req,"second_request":second_req,"second_response":second,"before_meta":before_meta,"after_old_publish_meta":after_meta,"before_window":before_window,"after_old_publish_window":after_window,"swapped_world_id":swapped_world,"swapped_publish_revisions":[v[1]["revision"] for v in reversed(captured)],"gap_meta":gap_meta,"rebuild_responses":suffix,"rebuilt_meta":rebuilt_meta,"next_response":next_response},"跨NPC高水位不误判；首次发布交换为2后1，缺口不可用，六轮连续后缀完成重建，旧发布不覆盖")


def main():
    parser=argparse.ArgumentParser();parser.add_argument("--output",type=Path);args=parser.parse_args()
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Taverns))
    with engine.connect() as connection:
        database=connection.scalar(text("SELECT VERSION()"))
    report={"project":"YourWorld","task":"https://github.com/River4646/YourWorld/issues/12","version":version(),"database":database,"redis":cache_redis.client.info("server")["redis_version"],"generated_at":datetime.now(timezone.utc).isoformat().replace("+00:00","Z"),"tests_run":result.testsRun,"failures":len(result.failures),"errors":len(result.errors),"passed":result.wasSuccessful(),"records":RECORDS,"limits":["Local deterministic stub only; 0 real MaaS calls.","No cloud deployment, CodeArts contribution, general memory benchmark, or public cache acceptance claimed.","C03/C05 use a controlled scheduling barrier around the stub; F04 injects Redis client errors without stopping the shared service.","Browser interaction and out-of-order rendering need separate verification."]}
    if args.output:
        args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"tests_run":result.testsRun,"passed":result.wasSuccessful(),"record_count":len(RECORDS)},ensure_ascii=False))
    raise SystemExit(0 if result.wasSuccessful() else 1)


if __name__=="__main__":main()
