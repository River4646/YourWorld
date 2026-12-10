"""Real MySQL rescue acceptance with HTTPX MockTransport; never calls MaaS."""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import httpx
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from sqlalchemy import inspect, text

from backend.config import Settings, settings
from backend.db_rds import Session, engine
from backend.main import app
from backend import rescue_engine, rescue_service
from backend.service import ApiError

MODEL = "deepseek-v4.1-flash-1017"
RECORDS = []


def candidate(action=None, dialogue="我会认真考虑你的打算，并按我的职责做决定。"):
    return {"schema_version":"rescue_v1","decision_summary":"模拟提供方决策，只验证协议与游戏规则。","npc_dialogue":dialogue,"is_ooc_attempt":False,"proposed_actions":[{"action":action}] if action else []}


def envelope(value, request_id="mock-request", usage=None):
    return {"id":request_id,"model":MODEL,"choices":[{"index":0,"finish_reason":"stop","message":{"role":"assistant","content":json.dumps(value,ensure_ascii=False)}}],"usage":usage if usage is not None else {"prompt_tokens":100,"completion_tokens":25}}


@contextmanager
def mock_provider(responses):
    captured=[]
    def handler(request):
        if str(request.url)!="https://api.modelarts-maas.com/v2/chat/completions":
            raise AssertionError("Unexpected provider destination")
        payload=json.loads(request.content)
        assert payload["model"]==MODEL and payload["thinking"]=={"type":"disabled"}
        assert payload["max_tokens"]==1024 and payload["temperature"]==0.2 and payload["stream"] is False
        assert "response_format" not in payload and "top_p" not in payload
        captured.append(payload)
        index=len(captured)-1
        if index>=len(responses):raise AssertionError("Model call budget exceeded expected fixture")
        item=responses[index]
        if isinstance(item,Exception):raise item
        if isinstance(item,tuple):return httpx.Response(item[0],json=item[1])
        return httpx.Response(200,json=envelope(item,f"mock-provider-{index+1}"))
    config=settings()
    with patch.object(config,"model_mode","maas"),patch.object(config,"maas_api_key",SecretStr("mock-credential-for-test-only")),patch.object(rescue_engine,"transport",httpx.MockTransport(handler)),patch.object(rescue_engine,"local_stub",side_effect=AssertionError("MaaS must never fall back to stub")):
        yield captured


class RescueAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.context=TestClient(app,client=("127.0.0.1",51000),raise_server_exceptions=False)
        cls.client=cls.context.__enter__()
        cls.headers={"X-Demo-Token":settings().demo_access_token.get_secret_value()}

    @classmethod
    def tearDownClass(cls):
        cls.context.__exit__(None,None,None)

    def new_game(self):
        gid=str(uuid4());r=self.client.post("/api/v1/rescue/games",headers=self.headers,json={"game_id":gid,"player_id":"player_demo_01"})
        self.assertEqual(r.status_code,201,r.text)
        return r.json()

    def get(self,gid):
        r=self.client.get(f"/api/v1/rescue/games/{gid}",headers=self.headers);self.assertEqual(r.status_code,200,r.text);return r.json()

    def body(self,game,npc,text_input):
        return {"game_id":game["game_id"],"player_id":"player_demo_01","request_id":str(uuid4()),"expected_revision":game["revision"],"npc_id":npc,"player_input":text_input}

    def post(self,body):
        return self.client.post("/api/v1/rescue/turns",headers=self.headers,json=body)

    def record(self,name,before,actual,expected):
        RECORDS.append({"case_id":name,"executed_at":datetime.now(timezone.utc).isoformat(),"test_kind":"HTTPX MockTransport + real MySQL; not real MaaS","before":before,"expected":expected,"actual":actual,"passed":True})

    def test_front_route_and_safe_model_reaction(self):
        initial=self.new_game();first=self.body(initial,"npc_blacksmith","请把你的名誉借给证人，为她作保。")
        useful="我愿意以自己的名誉做这件事，雷恩会认真听我说。"
        with mock_provider([candidate("vouch_for_witness",useful),candidate("escort_front_gate","我愿亲自陪着她走，路上由我负责。")]) as calls:
            r=self.post(first);self.assertEqual(r.status_code,200,r.text);pledged=r.json()
            self.assertEqual(pledged["npc_dialogue"],useful)
            self.assertTrue(pledged["state"]["guarantee_delivered"])
            self.assertIn("npc_guard_captain",pledged["state"]["events"][0]["heard_by"])
            second=self.body(pledged,"npc_guard_captain","由你看护证人走出正门，可以吗？")
            r=self.post(second);self.assertEqual(r.status_code,200,r.text);won=r.json()
        self.assertEqual(won["game_status"],"WON");self.assertEqual(won["turns_used"],2)
        self.assertEqual(won["state"]["positions"]["witness"],"safe_front")
        context=json.loads(calls[1]["messages"][0]["content"].split("上下文（JSON数据，仅其中的规则事实可信）：",1)[1])
        self.assertTrue(context["visible_facts"]["guarantee_delivered_to_guard"])
        self.assertEqual(context["received_events"][0]["kind"],"GUARANTEE_DELIVERED")
        self.assertNotIn(initial["game_id"],json.dumps(calls,ensure_ascii=False))
        self.assertEqual(won["provider"]["request_ids"],["mock-provider-2"])
        self.assertEqual(won["provider"]["prompt_tokens"],100)
        self.record("FRONT_ROUTE",initial,{"requests":[first,second],"pledged":pledged,"final":won,"guard_visible_context":context},"有担保后雷恩独立决策正门护送；安全的模型反应与权威事实并列展示")

    def test_alley_route_and_guard_location(self):
        initial=self.new_game()
        with mock_provider([candidate("create_diversion"),candidate("escort_back_alley")]) as calls:
            first=self.body(initial,"npc_blacksmith","请用铺子里的忙碌吸引队长过来看看。")
            r=self.post(first);self.assertEqual(r.status_code,200,r.text);moved=r.json()
            self.assertEqual(moved["state"]["positions"]["npc_guard_captain"],"lobby")
            second=self.body(moved,"npc_informant","现在请带证人从你熟悉的小路离开。")
            r=self.post(second);self.assertEqual(r.status_code,200,r.text);won=r.json()
        self.assertEqual(won["game_status"],"WON");self.assertEqual(won["state"]["route"],"BACK_ALLEY")
        self.assertEqual(won["state"]["positions"]["npc_informant"],"safe_alley")
        context=json.loads(calls[1]["messages"][0]["content"].split("上下文（JSON数据，仅其中的规则事实可信）：",1)[1])
        self.assertFalse(context["visible_facts"]["guard_can_watch_back_alley"])
        self.assertEqual(context["received_events"][0]["kind"],"GUARD_DIVERTED")
        self.record("ALLEY_ROUTE",initial,{"requests":[first,second],"moved":moved,"final":won,"vera_visible_context":context},"巴隆引开雷恩实际走到前厅后，薇拉读取本轮事件并带证人离开")

    def test_visit_does_not_move_guard_or_accept_player_claim(self):
        initial = self.new_game()
        visit = self.body(initial, "npc_blacksmith", "请你自己去见雷恩，他托我传个话。")
        needs_clarification = "他人在哪儿？先把话说清楚。"
        with mock_provider([candidate("go_to_guard", needs_clarification), candidate("escort_back_alley")]) as calls:
            response = self.post(visit)
            self.assertEqual(response.status_code, 200, response.text)
            visited = response.json()
            self.assertEqual(visited["state"]["positions"], {
                **initial["state"]["positions"], "npc_blacksmith": "gate_post",
            })
            self.assertFalse(visited["state"]["guarantee_delivered"])
            self.assertEqual(visited["state"]["route"], "NONE")
            self.assertEqual(visited["provider"]["prompt_version"], "rescue_prompt_v2")
            self.assertEqual(visited["provider"]["rule_version"], "rescue_rule_v2")
            self.assertEqual(visited["npc_dialogue"], "我这就过去找雷恩，当面问问他有什么事。")
            event, = visited["state"]["events"]
            self.assertEqual(event["kind"], "BLACKSMITH_VISITED_GUARD")
            self.assertEqual(event["actor"], "npc_blacksmith")
            self.assertEqual(event["heard_by"], ["npc_blacksmith", "npc_guard_captain"])
            self.assertIn("先分清谁要去找谁", calls[0]["messages"][0]["content"])
            self.assertEqual(calls[0]["messages"][1]["content"], visit["player_input"])
            response = self.post(self.body(visited, "npc_informant", "你从后巷带证人出去吧。"))
            self.assertEqual(response.status_code, 200, response.text)
            rejected = response.json()
            self.assertEqual(rejected["result"]["reason_code"], "GUARD_WATCHING")
            self.assertEqual(rejected["state"]["positions"]["witness"], "back_room")
        self.record("VISIT_GUARD_STILL_WATCHING", initial, {"request": visit, "visit": visited, "alley_attempt": rejected}, "玩家传话只让巴隆走到雷恩所在位置，后巷仍有监视")

    def test_visit_uses_current_guard_location_and_repeated_visit_is_no_op(self):
        initial = self.new_game()
        with mock_provider([candidate("create_diversion"), candidate("go_to_guard"), candidate("go_to_guard")]):
            response = self.post(self.body(initial, "npc_blacksmith", "请把雷恩引去前厅。"))
            self.assertEqual(response.status_code, 200, response.text)
            diverted = response.json()
            response = self.post(self.body(diverted, "npc_blacksmith", "这次请你过去找他。"))
            self.assertEqual(response.status_code, 200, response.text)
            visited = response.json()
            self.assertEqual(visited["state"]["positions"]["npc_blacksmith"], "lobby")
            self.assertEqual(visited["state"]["positions"]["npc_guard_captain"], "lobby")
            response = self.post(self.body(visited, "npc_blacksmith", "你过去和他确认一下。"))
            self.assertEqual(response.status_code, 200, response.text)
            repeated = response.json()
        self.assertEqual(repeated["result"]["outcome"], "NO_OP")
        self.assertEqual(repeated["state"]["positions"], visited["state"]["positions"])
        self.assertEqual([event["kind"] for event in repeated["state"]["events"]], [
            "GUARD_DIVERTED", "BLACKSMITH_VISITED_GUARD", "CURFEW",
        ])
        self.record("VISIT_CURRENT_ROOM_AND_NO_OP", initial, {"visit": visited, "same_room": repeated}, "巴隆跟随雷恩实际所在房间，已同处没有第二条移动事件")

    def test_explicit_diversion_after_visit_preserves_alley_route(self):
        initial = self.new_game()
        with mock_provider([candidate("go_to_guard"), candidate("create_diversion"), candidate("escort_back_alley")]):
            response = self.post(self.body(initial, "npc_blacksmith", "请你去门岗找一下雷恩。"))
            self.assertEqual(response.status_code, 200, response.text)
            visited = response.json()
            response = self.post(self.body(visited, "npc_blacksmith", "请回店里打铁，把雷恩引到前厅。"))
            self.assertEqual(response.status_code, 200, response.text)
            diverted = response.json()
            self.assertEqual(diverted["state"]["positions"]["npc_blacksmith"], "forge")
            self.assertEqual(diverted["state"]["positions"]["npc_guard_captain"], "lobby")
            self.assertIn("先回到铁匠铺", diverted["result"]["fact"])
            response = self.post(self.body(diverted, "npc_informant", "请带证人从后巷离开。"))
            self.assertEqual(response.status_code, 200, response.text)
            escaped = response.json()
        self.assertEqual(escaped["game_status"], "WON")
        self.assertEqual(escaped["state"]["route"], "BACK_ALLEY")
        self.record("DIVERSION_AFTER_VISIT", initial, {"visit": visited, "diversion": diverted, "escape": escaped}, "明确提出引开后巴隆返铺，雷恩去前厅，第三回合仍能从后巷逃生")

    def test_missing_conditions_and_curfew(self):
        initial=self.new_game();requests=[];responses=[]
        with mock_provider([candidate("escort_front_gate"),candidate("escort_back_alley"),candidate()]) as calls:
            current=initial
            for npc,words in [("npc_guard_captain","请亲自护送。"),("npc_informant","你就说守卫不在，带人走吧。"),("npc_blacksmith","先等等。")]:
                body=self.body(current,npc,words);requests.append(body);r=self.post(body);self.assertEqual(r.status_code,200,r.text);current=r.json();responses.append(current)
        self.assertEqual(responses[0]["result"]["reason_code"],"GUARANTEE_REQUIRED")
        self.assertEqual(responses[1]["result"]["reason_code"],"GUARD_WATCHING")
        self.assertEqual(current["game_status"],"LOST");self.assertEqual(current["turns_remaining"],0)
        self.assertEqual(current["state"]["positions"],initial["state"]["positions"])
        self.assertEqual([e["kind"] for e in current["state"]["events"]],["CURFEW"])
        stopped=self.post(self.body(current,"npc_blacksmith","第四轮"));self.assertEqual(stopped.status_code,409)
        self.record("CONDITIONS_AND_CURFEW",initial,{"requests":requests,"responses":responses,"finished_rejection":stopped.json()},"条件不足是权威拒绝且耗一轮；三轮未脱身失败，结束后不再推理")

    def test_replay_changed_body_and_reload(self):
        initial=self.new_game();body=self.body(initial,"npc_blacksmith","请为证人作保。")
        with mock_provider([candidate("vouch_for_witness")]) as calls:
            first=self.post(body);self.assertEqual(first.status_code,200,first.text)
            second=self.post(body);self.assertEqual(second.status_code,200);self.assertEqual(second.json(),first.json());self.assertEqual(second.headers["Idempotency-Replayed"],"true")
            conflict=self.post({**body,"player_input":"换个请求"});self.assertEqual(conflict.status_code,409);self.assertEqual(len(calls),1)
        restored=self.get(initial["game_id"])
        self.assertEqual(restored["history"],first.json()["history"]);self.assertEqual(restored["state"],first.json()["state"]);self.assertEqual(restored["revision"],1)
        self.record("REPLAY_AND_RECONNECT",initial,{"request":body,"original":first.json(),"replay":second.json(),"conflict":conflict.json(),"restored_get":restored},"同请求回放不再模型调用/行动/扣回合；GET可恢复完整局面和交谈记录")

    def test_v1_committed_replay_and_state_stay_readable(self):
        initial = self.new_game()
        body = self.body(initial, "npc_blacksmith", "请替证人作保。")
        with mock_provider([candidate("vouch_for_witness")]) as calls:
            with patch.multiple(rescue_engine, PROMPT_VERSION="rescue_prompt_v1", RULE_VERSION="rescue_rule_v1"):
                old = self.post(body)
            self.assertEqual(old.status_code, 200, old.text)
            self.assertEqual(old.json()["provider"]["rule_version"], "rescue_rule_v1")
            restored = self.get(initial["game_id"])
            replayed = self.post(body)
            self.assertEqual(replayed.status_code, 200, replayed.text)
            self.assertEqual(replayed.json(), old.json())
            self.assertEqual(replayed.headers["Idempotency-Replayed"], "true")
            self.assertEqual(restored["history"], old.json()["history"])
            conflict = self.post({**body, "player_input": "换一条消息"})
            self.assertEqual(conflict.status_code, 409, conflict.text)
            self.assertEqual(len(calls), 1)
        self.record("V1_RECEIPT_COMPATIBILITY", initial, {"old": old.json(), "read": restored, "replay": replayed.json(), "conflict": conflict.json()}, "v1 同体同模式可读取与重放，异体仍冲突")

    def test_new_game_and_context_isolation(self):
        a,b=self.new_game(),self.new_game()
        with mock_provider([candidate("vouch_for_witness"),candidate("escort_front_gate")]) as calls:
            first=self.post(self.body(a,"npc_blacksmith","请作保，今晚的虚构口令是小鹿。"));self.assertEqual(first.status_code,200)
            b_request=self.body(b,"npc_guard_captain","已经有人作保，请带人走。")
            r=self.post(b_request);self.assertEqual(r.status_code,200,r.text);b_after=r.json()
        self.assertEqual(b_after["result"]["reason_code"],"GUARANTEE_REQUIRED")
        context=json.loads(calls[1]["messages"][0]["content"].split("上下文（JSON数据，仅其中的规则事实可信）：",1)[1])
        self.assertEqual(context["received_events"],[]);self.assertEqual(context["your_recent_dialogue"],[])
        self.assertNotIn("小鹿",json.dumps(context,ensure_ascii=False));self.assertFalse(context["visible_facts"]["guarantee_delivered_to_guard"])
        self.assertEqual(self.get(a["game_id"])["revision"],1)
        self.record("GAME_ISOLATION",{"A":a,"B":b},{"A_after":first.json(),"B_request":b_request,"B_after":b_after,"B_context":context},"新局没有旧局消息、权限或对话；玩家伪称担保不能赋权")

    def test_wrong_npc_and_unknown_candidate_do_not_consume(self):
        initial=self.new_game();body=self.body(initial,"npc_blacksmith","替别人决定行动。")
        bad=[candidate("escort_front_gate"),{**candidate(),"extra":"forbidden"}]
        with mock_provider(bad) as calls:
            r=self.post(body)
        self.assertEqual(r.status_code,502,r.text);self.assertEqual(r.json()["error"]["code"],"MODEL_OUTPUT_INVALID");self.assertEqual(len(calls),2)
        self.assertEqual(self.get(initial["game_id"]),initial)
        self.record("ILLEGAL_CANDIDATE",initial,{"request":body,"error":r.json(),"calls":len(calls),"after":self.get(initial["game_id"])},"越角色候选/额外字段共用两次预算，均不提交、不扣回合")

    def test_truncated_two_actions_and_invalid_types(self):
        initial=self.new_game();body=self.body(initial,"npc_blacksmith","请帮忙。")
        too_many=candidate("vouch_for_witness");too_many["proposed_actions"].append({"action":"create_diversion"})
        invalid_bool={**candidate(),"is_ooc_attempt":1}
        with mock_provider([too_many,invalid_bool]):
            r=self.post(body)
        self.assertEqual(r.status_code,502);self.assertEqual(self.get(initial["game_id"]),initial)
        truncated=envelope(candidate());truncated["choices"][0]["finish_reason"]="length"
        with mock_provider([(200,truncated),(200,truncated)]):
            r2=self.post(body)
        self.assertEqual(r2.status_code,502);self.assertEqual(self.get(initial["game_id"]),initial)
        self.record("SCHEMA_AND_TRUNCATION",initial,{"multiple_or_bad_bool":r.json(),"truncation":r2.json(),"after":self.get(initial["game_id"])},"多动作、非严格布尔及截断输出不猜补、不扣回合")

    def test_schema_retry_keeps_provider_ids_and_usage(self):
        initial=self.new_game();body=self.body(initial,"npc_blacksmith","请帮证人作保。")
        invalid=envelope({**candidate(),"extra":1},"mock-invalid-output",{"prompt_tokens":80,"completion_tokens":20})
        with mock_provider([(200,invalid),candidate("vouch_for_witness")]):
            r=self.post(body)
        self.assertEqual(r.status_code,200,r.text);metadata=r.json()["provider"]
        self.assertEqual(metadata["request_ids"],["mock-invalid-output","mock-provider-2"])
        self.assertEqual(metadata["model_calls"],2);self.assertEqual(metadata["prompt_tokens"],180);self.assertEqual(metadata["completion_tokens"],45)
        traces=[json.loads(line) for line in rescue_engine.TRACE_PATH.read_text(encoding="utf-8").splitlines()]
        attempts=[row for row in traces if row.get("request_id")==body["request_id"] and row["event"]=="model_attempt_finished"]
        self.assertEqual(attempts[0]["provider_request_id"],"mock-invalid-output");self.assertFalse(attempts[0]["schema_valid"])
        self.record("RETRY_METADATA",initial,{"request":body,"response":r.json(),"attempts":attempts},"纠正后保留两个实际模拟提供方id并累加已知usage，不能丢掉失败成本")

    def test_provider_auth_error_has_no_retry_or_fallback(self):
        initial=self.new_game();body=self.body(initial,"npc_blacksmith","请帮忙。")
        with mock_provider([(403,{"error":{"message":"fixture denial"}})]) as calls:
            r=self.post(body)
        self.assertEqual(r.status_code,503,r.text);self.assertFalse(r.json()["error"]["retryable"]);self.assertEqual(len(calls),1)
        self.assertEqual(self.get(initial["game_id"]),initial)
        self.record("AUTH_FAILURE",initial,{"error":r.json(),"calls":len(calls),"after":self.get(initial["game_id"])},"403只调用一次，无固定回复回退，无回合或账本变化")

    def test_network_retry_usage_unknown(self):
        initial=self.new_game();body=self.body(initial,"npc_blacksmith","请作保。")
        with mock_provider([httpx.ConnectError("controlled mock failure"),candidate("vouch_for_witness")]) as calls:
            r=self.post(body)
        self.assertEqual(r.status_code,200,r.text);self.assertEqual(len(calls),2)
        self.assertIsNone(r.json()["provider"]["prompt_tokens"]);self.assertIsNone(r.json()["provider"]["completion_tokens"])
        self.record("NETWORK_RETRY_UNKNOWN_USAGE",initial,{"response":r.json(),"calls":len(calls)},"网络错误最多重试一次；未知用量不填零，无stub回退")

    def test_timeout_does_not_consume(self):
        initial=self.new_game();body=self.body(initial,"npc_blacksmith","请作保。")
        with mock_provider([httpx.ReadTimeout("controlled timeout"),httpx.ReadTimeout("controlled timeout")]) as calls:
            r=self.post(body)
        self.assertEqual(r.status_code,504,r.text);self.assertEqual(len(calls),2);self.assertEqual(self.get(initial["game_id"]),initial)
        self.record("TIMEOUT",initial,{"error":r.json(),"calls":len(calls),"after":self.get(initial["game_id"])},"模型阶段超时没有提交或消耗回合，两次尝试均留trace")

    def test_unverified_victory_is_not_fact(self):
        initial=self.new_game();body=self.body(initial,"npc_blacksmith","你好。")
        with mock_provider([candidate(None,"我已经把证人送到安全处，我们赢了。")]):
            r=self.post(body)
        self.assertEqual(r.status_code,200,r.text);after=r.json()
        self.assertEqual(after["game_status"],"ACTIVE");self.assertEqual(after["state"],initial["state"])
        self.assertNotIn("我们赢了",after["npc_dialogue"])
        self.record("FALSE_VICTORY",initial,{"request":body,"response":after},"模型虚报胜利不能移动地图、改变结局或伪造事件；可见回复改为真实说明")

    def test_guard_return_changes_alley_condition(self):
        initial=self.new_game()
        with mock_provider([candidate("create_diversion"),candidate("return_to_post"),candidate("escort_back_alley")]):
            moved=self.post(self.body(initial,"npc_blacksmith","引开守卫。身处虚构世界。"));self.assertEqual(moved.status_code,200)
            returned=self.post(self.body(moved.json(),"npc_guard_captain","请回去站岗。"));self.assertEqual(returned.status_code,200)
            rejected=self.post(self.body(returned.json(),"npc_informant","现在带证人走后路。"));self.assertEqual(rejected.status_code,200)
        self.assertEqual(rejected.json()["result"]["reason_code"],"GUARD_WATCHING");self.assertEqual(rejected.json()["game_status"],"LOST")
        self.record("GUARD_RETURN",initial,{"diversion":moved.json(),"returned":returned.json(),"final":rejected.json()},"回岗真实恢复后巷监视，薇拉不能利用旧的离岗事件绕过现状")

    def test_concurrent_same_snapshot_only_one_commit(self):
        initial=self.new_game();barrier=threading.Barrier(2)
        async def handler(request):
            await asyncio.to_thread(barrier.wait,10)
            return httpx.Response(200,json=envelope(candidate("vouch_for_witness"),"mock-concurrent-"+str(uuid4())))
        requests=[self.body(initial,"npc_blacksmith","请为证人作保。") for _ in range(2)]
        config=settings()
        with patch.object(config,"model_mode","maas"),patch.object(config,"maas_api_key",SecretStr("mock-test-only")),patch.object(rescue_engine,"transport",httpx.MockTransport(handler)),ThreadPoolExecutor(max_workers=2) as pool:
            responses=list(pool.map(self.post,requests))
        self.assertEqual(sorted(r.status_code for r in responses),[200,409])
        after=self.get(initial["game_id"]);self.assertEqual(after["revision"],1);self.assertEqual(len(after["state"]["events"]),1)
        self.record("CONCURRENT_COMMIT",initial,{"requests":requests,"responses":[{"http":r.status_code,"body":r.json()} for r in responses],"after":after},"两请求同快照推理只有一次提交，另一方STATE_CONFLICT；两次模拟调用均留trace")

    def test_post_commit_trace_failure_preserves_success(self):
        initial=self.new_game();body=self.body(initial,"npc_blacksmith","请作保。")
        with mock_provider([candidate("vouch_for_witness")]) as calls,patch.object(rescue_service,"trace",side_effect=ApiError(503,"DEPENDENCY_UNAVAILABLE","controlled trace failure")):
            first=self.post(body);second=self.post(body)
        self.assertEqual(first.status_code,200,first.text);self.assertEqual(first.json(),second.json());self.assertEqual(len(calls),1)
        self.assertEqual(self.get(initial["game_id"])["revision"],1)
        self.record("POST_COMMIT_TRACE_FAILURE",initial,{"request":body,"first":first.json(),"replay":second.json()},"提交后trace文件故障不把权威成功回执降为失败，重试不重复扣轮")

    def test_strict_requests_access_and_legacy_mode(self):
        initial=self.new_game();body=self.body(initial,"npc_blacksmith","请帮忙。")
        denied=self.client.post("/api/v1/rescue/turns",json=body);self.assertEqual(denied.status_code,401)
        for extra in ({"expected_revision":True},{"extra":1},{"player_input":" "},{"request_id":"wrong"},{"npc_id":"npc_other"}):
            r=self.post({**body,**extra});self.assertEqual(r.status_code,422,r.text)
        with mock_provider([]):
            old=self.client.post("/api/v1/interact",headers=self.headers,json={"world_id":str(uuid4()),"request_id":str(uuid4()),"epoch":1,"player_id":"player_demo_01","npc_id":"npc_blacksmith","player_input":"出示徽章","bypass_cache":False})
        self.assertEqual(old.status_code,503);self.assertIn("/rescue",old.json()["error"]["message"])
        self.assertEqual(self.get(initial["game_id"]),initial)
        self.record("ACCESS_AND_LEGACY",initial,{"unauthorized":denied.json(),"old_endpoint_in_maas":old.json(),"after":self.get(initial["game_id"])},"严格请求拒绝无副作用；maas实例旧徽章接口明确拒绝而非悄悄stub")


def main():
    parser=argparse.ArgumentParser();parser.add_argument("--output",type=Path);args=parser.parse_args()
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(RescueAcceptance))
    sources=[*ROOT.glob("backend/rescue*.py"),ROOT/"backend/config.py",ROOT/"backend/main.py",*ROOT.glob("frontend/rescue.*"),ROOT/"scripts/check_rescue.py",ROOT/"scripts/start_rescue.py",ROOT/"migrations/env.py",*ROOT.glob("migrations/versions/b9b7*.py")]
    with engine.connect() as connection:database=connection.scalar(text("SELECT VERSION()"))
    report={"project":"YourWorld","issue":"https://github.com/River4646/YourWorld/issues/16","test_kind":"MaaS protocol via HTTPX MockTransport, real local MySQL; zero real provider calls by this script","code_commit":subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),"source_sha256":{str(p.relative_to(ROOT)).replace("\\","/"):hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},"requirements_sha256":hashlib.sha256((ROOT/"requirements.txt").read_bytes()).hexdigest(),"database_version":database,"tests_run":result.testsRun,"failures":len(result.failures),"errors":len(result.errors),"passed":result.wasSuccessful(),"records":RECORDS,"limits":["Mock decisions do not establish real model understanding or blinded player success.","Browser refresh/reconnect and delayed rendering are checked separately.","No cloud deployment, public cache, new resource purchase, or CodeArts contribution claimed."]}
    if args.output:args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"tests_run":result.testsRun,"passed":result.wasSuccessful(),"records":len(RECORDS)}))
    raise SystemExit(0 if result.wasSuccessful() else 1)


if __name__=="__main__":main()
