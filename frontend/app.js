"use strict";
const $ = id => document.getElementById(id);
const player = "player_demo_01";
const badgeLine = "我把队长的徽章给你看，这批箭能打八折吗？";
const names = {npc_blacksmith:"巴隆",npc_informant:"薇拉",npc_guard_captain:"雷恩"};
let activeWorld = null, npc = "npc_blacksmith", generation = 0, busy = false;
const worlds = new Map();
const pendingInteractions = new Map(), pendingResets = new Map();

function notice(message) { $("notice").textContent = message; }
function refreshButtons() {
  const pending = pendingInteractions.has(activeWorld) || pendingResets.has(activeWorld);
  $("send").disabled = busy || !activeWorld || pending; $("reset").disabled = busy || !activeWorld || pending;
  $("new-world").disabled = busy; $("connect").disabled = busy;
  $("retry-interact").hidden = !pendingInteractions.has(activeWorld); $("retry-reset").hidden = !pendingResets.has(activeWorld);
  $("retry-interact").disabled = busy; $("retry-reset").disabled = busy;
}
function isCurrent(world, ticket, result) {
  const current = worlds.get(world);
  return ticket === generation && activeWorld === world && result.world_id === world && current && (result.epoch > current.epoch || (result.epoch === current.epoch && result.revision >= current.revision));
}
function accept(world, ticket, result) {
  if (!isCurrent(world, ticket, result)) return false;
  worlds.set(world,{epoch:result.epoch,revision:result.revision});
  return true;
}
async function api(path, body, admin = false) {
  const headers = {"X-Demo-Token":$("demo-token").value};
  if(body) headers["Content-Type"] = "application/json";
  if(admin) headers["X-Admin-Token"] = $("admin-token").value;
  const response = await fetch(path,{method:body?"POST":"GET",headers,body:body?JSON.stringify(body):undefined});
  const result = await response.json();
  if(!response.ok) throw Object.assign(new Error(result.error?.message || "请求失败"),{code:result.error?.code,status:response.status});
  return result;
}
function addWorld(id, epoch = 0, revision = 0) {
  if(!worlds.has(id)) {
    const option = document.createElement("option"); option.value=id; option.textContent=`世界 ${worlds.size+1} · ${id.slice(0,8)}`; $("world-select").append(option);
    worlds.set(id,{epoch,revision});
  }
  activeWorld=id; $("world-select").value=id; generation++;
  $("dialogue").replaceChildren(); $("interaction").textContent="尚未交谈";
  $("states").replaceChildren(); $("npc-status").textContent="正在读取当前世界…"; refreshButtons();
}
function displayTelemetry(result) {
  $("version").textContent=`${result.world_id} · 代际 ${result.epoch} / 版本 ${result.revision}`;
  $("states").replaceChildren();
  for(const state of result.world_states) {
    const label=document.createElement("dt"),value=document.createElement("dd"); label.textContent=state.state_name;
    value.textContent=state.state_key==="blacksmith_discount_rate"?(state.state_value===0.8?"八折":state.state_value===1?"原价":"九折"):typeof state.state_value==="boolean"?(state.state_value?"是":"否"):String(state.state_value);
    $("states").append(label,value);
  }
  $("npc-status").replaceChildren();
  for(const [id,status] of Object.entries(result.npc_status_map)) {
    const node=document.createElement("div"),title=document.createElement("strong"),emotion=document.createElement("small"); node.className="npc-state"; title.textContent=status.npc_name;
    const e=status.current_emotion; emotion.textContent=`信任 ${e.trust} · 愤怒 ${e.anger} · 恐惧 ${e.fear} · 喜悦 ${e.joy}`; node.append(title,emotion);
    for(const memory of status.memory_anchors) {const p=document.createElement("p");p.className="memory";p.textContent=`${memory.source_kind} · ${memory.summary_text}`;node.append(p);}
    $("npc-status").append(node);
  }
}
async function poll(world=activeWorld,ticket=generation) {
  if(!world) return;
  try {const result=await api(`/api/v1/telemetry?world_id=${encodeURIComponent(world)}&player_id=${player}`);if(accept(world,ticket,result)) displayTelemetry(result);}
  catch(error) {if(ticket===generation&&world===activeWorld) notice(error.message);}
}
function bubble(who,text,isPlayer=false) {const p=document.createElement("p"),label=document.createElement("strong");p.className=`bubble${isPlayer?" player":""}`;label.textContent=who;p.append(label,document.createTextNode(text));$("dialogue").append(p);$("dialogue").scrollTop=$("dialogue").scrollHeight;}
$("new-world").onclick=async()=>{busy=true;refreshButtons();try{const id=crypto.randomUUID();const result=await api("/api/v1/worlds",{world_id:id,player_id:player,seed_version:"demo_v1"});addWorld(id,result.epoch,result.revision);notice("新世界已建立，背包有真实徽章。先找巴隆，再问雷恩。");await poll();}catch(error){notice(error.message);}finally{busy=false;refreshButtons();}};
$("world-select").onchange=()=>{if(!$("world-select").value)return;addWorld($("world-select").value);poll();};
$("connect").onclick=async()=>{const id=$("world-id").value.trim().toLowerCase();if(!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(id)){notice("请输入完整世界 UUID。");return;}addWorld(id);await poll();};
document.querySelectorAll("[data-npc]").forEach(button=>button.onclick=()=>{npc=button.dataset.npc;document.querySelectorAll("[data-npc]").forEach(b=>b.classList.toggle("selected",b===button));$("talking-to").textContent=`与${names[npc]}交谈`;});
$("badge-line").onclick=()=>{$("player-input").value=badgeLine;};
$("guard-line").onclick=()=>{$("player-input").value="巴隆转告你我的徽章和八折了吗？";document.querySelector('[data-npc="npc_guard_captain"]').click();};
async function submitInteraction(body) {
  const world=body.world_id,ticket=generation,target=body.npc_id,input=body.player_input;
  pendingInteractions.set(world,body);busy=true;refreshButtons();
  try {
    const result=await api("/api/v1/interact",body);pendingInteractions.delete(world);
    if(accept(world,ticket,result)) {bubble("你",input,true);bubble(names[target],result.npc_dialogue);$("interaction").textContent=JSON.stringify({版本:result.revision,动作:result.action_results,状态变化:result.world_mutations,召回记忆:result.telemetry.recalled_memories,真实模型调用:result.telemetry.model_calls},null,2);notice("交互已提交。");await poll(world,ticket);}
  }catch(error){
    if(error.status && error.status < 500) pendingInteractions.delete(world);
    if(ticket===generation&&world===activeWorld){notice(pendingInteractions.has(world)?`${error.message} 结果尚未确认，请点“用原请求确认上次交互”。`:error.message);if(error.code==="STATE_CONFLICT"||error.code==="EPOCH_CONFLICT")await poll(world,ticket);}
  }
  finally {busy=false;refreshButtons();}
}
$("chat-form").onsubmit=async event=>{
  event.preventDefault();if(busy||!activeWorld||pendingInteractions.has(activeWorld)||pendingResets.has(activeWorld)||!$("player-input").value.trim())return;
  await submitInteraction({request_id:crypto.randomUUID(),world_id:activeWorld,epoch:worlds.get(activeWorld).epoch,player_id:player,npc_id:npc,player_input:$("player-input").value,bypass_cache:false});
};
async function submitReset(body) {
  const world=body.world_id,ticket=generation;pendingResets.set(world,body);busy=true;refreshButtons();
  try{const result=await api("/api/v1/reset",body,true);pendingResets.delete(world);if(accept(world,ticket,result)){generation++;$("dialogue").replaceChildren();$("interaction").textContent="当前世界已重置，旧交谈结果已清除。";notice("只重置了当前世界；其余世界保持原状。");await poll();}}
  catch(error){if(error.status&&error.status<500)pendingResets.delete(world);if(ticket===generation){notice(pendingResets.has(world)?`${error.message} 结果尚未确认，请点“用原请求确认上次重置”。`:error.message);if(error.code==="EPOCH_CONFLICT")await poll(world,ticket);}}finally{busy=false;refreshButtons();}
}
$("reset").onclick=async()=>{
  if(busy||!activeWorld||pendingInteractions.has(activeWorld)||pendingResets.has(activeWorld))return;
  await submitReset({request_id:crypto.randomUUID(),world_id:activeWorld,player_id:player,expected_epoch:worlds.get(activeWorld).epoch});
};
$("retry-interact").onclick=()=>{const body=pendingInteractions.get(activeWorld);if(!busy&&body)submitInteraction(body);};
$("retry-reset").onclick=()=>{const body=pendingResets.get(activeWorld);if(!busy&&body)submitReset(body);};
setInterval(()=>poll(),2000);
