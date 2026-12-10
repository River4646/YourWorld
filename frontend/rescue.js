"use strict";
const el = id => document.getElementById(id);
const PLAYER = "player_demo_01";
const localPlay = document.body.dataset.localPlay === "true";
const missionBrief = el("mission-copy").textContent;
const LAST_GAME = "yourworld.rescue.lastGame";
const PENDING = "yourworld.rescue.pending";
const names = {
  npc_blacksmith:"巴隆",npc_informant:"薇拉",npc_guard_captain:"雷恩"
};
const places = {
  forge:"铁匠铺",lobby:"前厅",gate_post:"门岗",back_room:"后房",back_alley:"后巷",safe_front:"正门外安全处",safe_alley:"巷口外安全处"
};
const descriptions = {
  npc_blacksmith:"他的信誉在镇上颇有分量，炉火旁总是叮当作响。",npc_informant:"熟悉酒馆周围的路，却从不肯无谓地冒险。",npc_guard_captain:"守着出口，也看得见后巷。他认真对待自己的职责。"
};
const spots = {
  forge:[145,315],lobby:[445,215],gate_post:[665,130],back_room:[175,115],back_alley:[665,350],safe_front:[825,105],safe_alley:[825,325]
};
let game = null, selectedNpc = "npc_blacksmith", generation = 0, busy = false, mode = null;
let pending = null;
try {
  pending = JSON.parse(sessionStorage.getItem(PENDING) || "null");
}
catch {
  sessionStorage.removeItem(PENDING);
}
function say(text) {
  el("notice").textContent = text;
}
function rememberPending(value) {
  pending=value;
  if(value)sessionStorage.setItem(PENDING,JSON.stringify(value));
  else sessionStorage.removeItem(PENDING);
}
function controls() {
  const ownPending = pending && game && pending.game_id===game.game_id;
  const ready = game && game.game_status==="ACTIVE" && !busy && !ownPending;
  el("rescue-input").disabled=!ready;
  el("send-turn").disabled=!ready;
  el("new-game").disabled=busy;
  el("reconnect").disabled=busy;
  el("connect-game").disabled=busy;
  el("retry").hidden=!ownPending;
  el("retry").disabled=busy;
  el("new-game").textContent=game?(game.game_status==="ACTIVE"?"另开一局":"再来一局"):"开始营救";
}
function selectNpc(npc) {
  selectedNpc=npc;
  for (const button of document.querySelectorAll("[data-npc]")) {
    const selected = button.dataset.npc === npc;
    button.classList.toggle("chosen", selected);
    button.setAttribute("aria-pressed", String(selected));
  }
  for (const button of document.querySelectorAll("[data-map-npc]")) {
    const selected = button.dataset.mapNpc === npc;
    button.classList.toggle("selected", selected);
    button.setAttribute("aria-pressed", String(selected));
  }
  el("talk-title").textContent=`与${names[npc]}交谈`;
  el("npc-description").textContent=descriptions[npc]+(game?` 此刻在${places[game.state.positions[npc]]}。`:"");
}
function positionMarker(marker,place,witness=false,horizontalOffset=0) {
  const point=[...spots[place]];
  if(witness) {
    if(place==="back_room"){
      point[0]=108;
      point[1]=135;
    }
    else if(place==="safe_front"||place==="safe_alley")point[1]+=52;
  }
  marker.style.left=`${point[0]/9}%`;
  marker.style.marginLeft=`${horizontalOffset}px`;
  marker.style.top=`${point[1]/4.4}%`;
  marker.setAttribute("aria-label",witness?`证人在${places[place]}`:`与${names[marker.dataset.mapNpc]}交谈，位于${places[place]}`);
}
function drawMap(state) {
  const positions=state.positions;
  const samePlace=positions.npc_blacksmith===positions.npc_guard_captain;
  document.querySelectorAll("[data-map-npc]").forEach(marker=>{
    const npc=marker.dataset.mapNpc;
    const offset=samePlace?({npc_blacksmith:-24,npc_guard_captain:24}[npc]||0):0;
    positionMarker(marker,positions[npc],false,offset);
  });
  positionMarker(el("witness-marker"),state.positions.witness,true);
  el("front-route").classList.toggle("active",state.route==="FRONT_GATE");
  el("alley-route").classList.toggle("active",state.route==="BACK_ALLEY");
}
function drawHistory(history) {
  const box=el("conversation");
  box.replaceChildren();
  if(!history.length) {
    const p=document.createElement("p");
    p.className="empty";
    p.textContent="选一个人，说说你的打算。每次成功提交的交谈都会消耗一回合。";
    box.append(p);
  }
  for(const turn of history) {
    const item=document.createElement("article");
    item.className="turn-message";
    const you=document.createElement("p");
    you.className="you";
    you.textContent=`第${turn.revision}次交谈 · 你对${names[turn.npc_id]}说：${turn.player_input}`;
    const reply=document.createElement("p");
    reply.className="reply";
    const who=document.createElement("strong");
    who.textContent=names[turn.npc_id];
    reply.append(who,document.createTextNode(turn.npc_dialogue));
    const fact=document.createElement("p");
    fact.className=`fact${turn.result.outcome==="REJECTED"?" reject":""}`;
    fact.textContent=`实际发生：${turn.result.fact}`;
    item.append(you,reply,fact);
    box.append(item);
  }
  box.scrollTop=box.scrollHeight;
}
function render(result) {
  game=result;
  localStorage.setItem(LAST_GAME,result.game_id);
  el("game-id").value=result.game_id;
  el("game-short").textContent=`本局 ${result.game_id.slice(0,8)}`;
  const pips=el("turn-pips");
  pips.setAttribute("aria-label",`剩余${result.turns_remaining}回合`);
  [...pips.children].forEach((pip,index)=>pip.classList.toggle("used",index<result.turns_used));
  el("turn-count").textContent=result.game_status==="WON"?"宵禁前脱身":result.game_status==="LOST"?"宵禁已至":`还剩 ${result.turns_remaining} 次交谈`;
  const mission=document.querySelector(".mission");
  mission.classList.toggle("won",result.game_status==="WON");
  mission.classList.toggle("lost",result.game_status==="LOST");
  el("map-curfew").hidden=result.game_status!=="LOST";
  if(result.game_status==="WON") {
    el("mission-title").textContent=result.state.route==="FRONT_GATE"?"证人从正门安全离开":"证人从后巷安全脱身";
    el("mission-copy").textContent=result.state.route==="FRONT_GATE"?"雷恩亲自护送，担保与信任变成了真正的行动。证人已到安全处。":"薇拉抓住了出口无人监视的时机。证人已到安全处。";
  }
  else if(result.game_status==="LOST") {
    el("mission-title").textContent="钟声响起，证人没能脱身";
    el("mission-copy").textContent="三次交谈已经用尽。看看谁收到了消息、谁仍守着出口，再开一局换个打算。";
  }
  else {
    el("mission-title").textContent="证人还藏在后房";
    el("mission-copy").textContent=missionBrief;
  }
  drawMap(result.state);
  selectNpc(selectedNpc);
  drawHistory(result.history);
  const {witness,npc_blacksmith,npc_guard_captain,npc_informant}=result.state.positions;
  el("map-fact").textContent=`证人在${places[witness]}，巴隆在${places[npc_blacksmith]}，雷恩在${places[npc_guard_captain]}，薇拉在${places[npc_informant]}。`;
  el("events").replaceChildren();
  for(const event of result.state.events) {
    const item=document.createElement("li"),meta=document.createElement("small");
    item.append(document.createTextNode(event.text));
    meta.textContent=`第${event.turn}次交谈 · ${event.heard_by.map(npc=>names[npc]).join("、")}知悉`;
    item.append(meta);
    el("events").append(item);
  }
  if(!result.state.events.length){
    const item=document.createElement("li");
    item.className="empty";
    item.textContent="还没有发生改变局面的行动。";
    el("events").append(item);
  }
  el("debug-data").textContent=JSON.stringify({
    局:result.game_id,版本:result.revision,模式:mode?.mode,角色回执:result.history.map(turn=>({
      请求:turn.request_id,角色:turn.npc_id,提交结果:turn.result,模型:turn.provider
    }))
  },null,2);
  controls();
}
function accept(result,ticket,id) {
  if(ticket!==generation||result.game_id!==id||(game&&game.game_id!==id))return false;
  if(game&&result.revision<game.revision)return false;
  render(result);
  return true;
}
async function api(path,body) {
  const headers = localPlay
    ? {"X-YourWorld-Local-Play": "1"}
    : {"X-Demo-Token": el("rescue-token").value};
  if (body) headers["Content-Type"] = "application/json";
  const response = await fetch(path, {
    method: body ? "POST" : "GET",
    headers,
    body: body ? JSON.stringify(body) : undefined,
  });
  let result;
  try{
    result=await response.json();
  }
  catch{
    throw new Error("连接未获确认，请使用原请求确认结果。");
  }
  if(!response.ok)throw Object.assign(new Error(result.error?.message||"请求未完成"),{
    status:response.status,code:result.error?.code
  });
  return result;
}
async function loadMode() {
  mode=await api("/api/v1/rescue/config");
  el("mode-label").textContent=mode.label;
}
async function loadGame(id) {
  const ticket=++generation;
  game=null;
  busy=true;
  controls();
  try{
    await loadMode();
    const result=await api(`/api/v1/rescue/games/${encodeURIComponent(id)}`);
    if(ticket===generation){
      render(result);
      el("connection-details").open=false;
      say(pending&&pending.game_id===id?"上一条交谈尚未确认，请用原请求确认。":"已读回本局的位置、事件与剩余回合。");
    }
  }
  catch(error){
    if(ticket===generation)say(error.message);
  }
  finally{
    busy=false;
    controls();
  }
}
el("new-game").onclick=async()=>{
  if(busy)return;
  const ticket=++generation;
  const id=crypto.randomUUID();
  busy=true;
  controls();
  try{
    await loadMode();
    const result=await api("/api/v1/rescue/games",{
      game_id:id,player_id:PLAYER
    });
    if(ticket===generation){
      game=null;
      render(result);
      el("rescue-input").value="";
      el("connection-details").open=false;
      say("营救开始。点地图上的人物，或在右侧选择角色，自由说出你的打算。");
    }
  }
  catch(error){
    if(ticket===generation)say(error.message);
  }
  finally{
    busy=false;
    controls();
  }
};
el("reconnect").onclick=()=>{
  const id=localStorage.getItem(LAST_GAME);
  if(id)loadGame(id);
  else el("new-game").click();
};
el("connect-game").onclick=()=>{
  const id=el("game-id").value.trim().toLowerCase();
  if(/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(id))loadGame(id);
  else say("请输入有效的本局UUID。");
};
document.querySelectorAll("[data-npc]").forEach(button=>button.onclick=()=>selectNpc(button.dataset.npc));
document.querySelectorAll("[data-map-npc]").forEach(button=>button.onclick=()=>selectNpc(button.dataset.mapNpc));
async function submit(body) {
  const ticket=generation,id=body.game_id;
  rememberPending(body);
  busy=true;
  controls();
  say("对方正在考虑你的话…");
  try{
    const result=await api("/api/v1/rescue/turns",body);
    rememberPending(null);
    if(accept(result,ticket,id)){
      el("rescue-input").value="";
      say(result.game_status==="WON"?"营救成功。行动已经反映在地图上。":result.game_status==="LOST"?"本局结束，可以再来一局。":"交谈已提交，看看人物位置和刚发生的事。");
    }
  }
  catch(error){
    if(error.status&&error.status<500)rememberPending(null);
    if(error.code==="MODEL_OUTPUT_INVALID"||error.code==="MODEL_TIMEOUT")rememberPending(null);
    if(ticket===generation){
      say(error.message+(pending?" 使用原请求确认，避免重复消耗回合。":""));
      if(error.code==="STATE_CONFLICT"||error.code==="GAME_FINISHED"){
        try{
          const latest=await api(`/api/v1/rescue/games/${id}`);
          accept(latest,ticket,id);
        }
        catch{
        }
      }
    }
  }
  finally{
    busy=false;
    controls();
  }
}
el("rescue-form").onsubmit=event=>{
  event.preventDefault();
  if(busy||!game||game.game_status!=="ACTIVE"||(pending&&pending.game_id===game.game_id)||!el("rescue-input").value.trim())return;
  submit({
    game_id:game.game_id,request_id:crypto.randomUUID(),player_id:PLAYER,expected_revision:game.revision,npc_id:selectedNpc,player_input:el("rescue-input").value
  });
};
el("retry").onclick=()=>{
  if(!busy&&pending&&game&&pending.game_id===game.game_id)submit(pending);
};
drawMap({
  positions:{
    npc_blacksmith:"forge",npc_informant:"back_room",npc_guard_captain:"gate_post",witness:"back_room"
  },route:"NONE"
});
selectNpc(selectedNpc);
controls();
const saved=localStorage.getItem(LAST_GAME);
if (saved) el("game-id").value = saved;
if (localPlay) {
  el("connection-details").hidden = true;
  say("正在连接本机试玩…");
  el("reconnect").click();
} else if (saved) {
  say("发现上一局。输入演示口令后点「连接 / 继续本局」读回进度。");
}
