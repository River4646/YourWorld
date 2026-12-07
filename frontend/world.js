"use strict";

const apiRoot = "/api/v1/world";
const playerId = "player_demo_01";
const lastGameKey = "yourworld.world.lastGame";
const pendingKey = "yourworld.world.pending";
const uuidPattern = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
const modelFailuresBeforeCommit = new Set(["MODEL_TIMEOUT", "MODEL_OUTPUT_INVALID", "WORLD_MODEL_UNAVAILABLE"]);
const el = id => document.getElementById(id);
const localPlay = document.body.dataset.localPlay === "true";
const token = el("world-token");
const board = el("world-board");
const preview = el("map-preview");
const actorNames = {
  npc_blacksmith: ["巴", "巴隆"],
  npc_informant: ["薇", "薇拉"],
  npc_guard_captain: ["雷", "雷恩"],
  witness: ["证", "证人"],
  exit: ["巷", "后巷出口"],
  player: ["你", "你"],
};
let game = null;
let mode = null;
let busy = false;
let selectedId = null;
let previewPoint = null;
let lastGame = readStorage("localStorage", lastGameKey);
let pending = readStorage("sessionStorage", pendingKey);

function readStorage(storage, key) {
  try {
    return JSON.parse(window[storage].getItem(key));
  } catch {
    return null;
  }
}

function writeStorage(storage, key, value) {
  try {
    if (value === null) window[storage].removeItem(key);
    else window[storage].setItem(key, JSON.stringify(value));
  } catch {
    // Continue the current game when the browser blocks storage.
  }
}

function rememberPending(value) {
  pending = value;
  writeStorage("sessionStorage", pendingKey, value);
}

function say(message) {
  el("world-notice").textContent = message;
}

function make(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

function selectedObject() {
  return game?.state.objects.find(object => object.object_id === selectedId && (object.movable || object.location === "inventory"));
}

function ready() {
  return game?.game_status === "ACTIVE" && !busy && !pending;
}

function renderControls() {
  const active = ready();
  const object = selectedObject();
  el("world-start").disabled = busy || !!pending;
  el("world-resume").hidden = !lastGame;
  el("world-resume").disabled = busy;
  el("world-load").disabled = busy;
  el("world-restart").hidden = !game;
  el("world-restart").disabled = busy || !!pending;
  el("world-retry").hidden = !pending;
  el("world-retry").disabled = busy;
  for (const id of ["world-idea", "world-craft", "world-dialogue", "world-talk", "world-map-focus", "world-pick", "world-deselect"]) {
    el(id).disabled = !active;
  }
  for (const button of el("world-objects").querySelectorAll("button")) {
    button.disabled = !active || button.dataset.fixed === "true";
  }
  el("object-tools").hidden = !object || game?.game_status === "WON";
  el("world-pick").hidden = !object?.movable || object.location !== "map";
  board.setAttribute("aria-disabled", String(!active));
  board.tabIndex = active ? 0 : -1;
  el("map-help").textContent = game?.game_status === "WON"
    ? "证人已经安全离开。"
    : object
      ? `已选${object.name}。点地图摆放或移动。也可用方向键选位置，按 Enter 摆放。`
      : "点地图或按方向键移动角色。选中物件后，可点地图摆放。";
  if (!active) renderPreview(null);
}

function position(node, point, state) {
  node.style.left = `${100 * point.x / state.width}%`;
  node.style.top = `${100 * point.y / state.height}%`;
}

function dimensions(node, box, state) {
  node.style.width = `${100 * box.width / state.width}%`;
  node.style.height = `${100 * box.height / state.height}%`;
}

function drawObject(object, state) {
  const node = make("div", "map-object", object.name);
  node.title = object.name;
  node.dataset.objectId = object.object_id;
  node.classList.toggle("ellipse", object.shape === "ellipse");
  node.classList.toggle("blocker", object.object_id === state.visibility.blocker_id);
  node.classList.toggle("selected", object.object_id === selectedId);
  position(node, object, state);
  dimensions(node, object, state);
  return node;
}

function drawActor(key, point, state, label) {
  const [icon, name] = actorNames[key];
  const actor = make("div", "actor");
  actor.dataset.actor = key;
  actor.append(make("span", "actor-icon", icon), make("span", "actor-label", label || name));
  position(actor, point, state);
  return actor;
}

function drawMap() {
  const state = game.state;
  board.style.setProperty("--map-ratio", `${state.width} / ${state.height}`);
  board.style.setProperty("--cell-width", `${100 / state.width}%`);
  board.style.setProperty("--cell-height", `${100 / state.height}%`);
  el("map-idle").hidden = true;
  el("map-walls").replaceChildren(...state.walls.map(wall => {
    const node = make("div", "wall");
    position(node, wall, state);
    dimensions(node, wall, state);
    return node;
  }));

  const { from, to, blocked } = state.visibility;
  const ray = make("div", "sight-ray");
  const dx = to.x - from.x;
  const dy = to.y - from.y;
  position(ray, from, state);
  ray.style.width = `${100 * Math.hypot(dx, dy) / state.width}%`;
  ray.style.transform = `rotate(${Math.atan2(dy, dx)}rad)`;
  ray.classList.toggle("blocked", blocked);
  el("map-sight").replaceChildren(ray);
  const status = el("sight-status");
  status.dataset.blocked = String(blocked);
  status.textContent = blocked ? "雷恩的视线已挡住" : "雷恩能看见后巷出口";

  el("map-objects").replaceChildren(...state.objects.filter(object => object.location === "map").map(object => drawObject(object, state)));
  const saved = game.game_status === "WON";
  const atExit = ([key, point]) => saved && key !== "npc_guard_captain" && point.x === state.exit.x && point.y === state.exit.y;
  const actors = Object.entries(state.positions).filter(entry => !atExit(entry)).map(([key, point]) => drawActor(key, point, state));
  actors.push(drawActor("exit", state.exit, state, saved ? "薇拉与证人已到出口" : ""));
  actors.push(drawActor("player", state.player, state));
  el("map-actors").replaceChildren(...actors);
  el("witness-status").textContent = saved ? "营救成功 · 证人已到安全处" : "证人在酒馆里等候。";
}

function renderPreview(point) {
  previewPoint = point;
  const object = selectedObject();
  preview.hidden = !object || !point;
  if (preview.hidden) return;
  preview.classList.toggle("ellipse", object.shape === "ellipse");
  position(preview, point, game.state);
  dimensions(preview, object, game.state);
}

function drawInventory() {
  const { materials, objects } = game.state;
  el("world-materials").replaceChildren(...materials.map(material => make("li", "", `${material.name} × ${material.quantity}`)));
  el("object-empty").hidden = objects.length > 0;
  el("world-objects").replaceChildren(...objects.map(object => {
    const item = make("li");
    const button = make("button");
    button.type = "button";
    button.dataset.objectId = object.object_id;
    const onMap = object.location === "map";
    button.dataset.fixed = String(onMap && !object.movable);
    button.setAttribute("aria-pressed", String(object.object_id === selectedId));
    const icon = make("span", `object-icon ${object.shape}`);
    icon.setAttribute("aria-hidden", "true");
    const label = make("span");
    const location = onMap ? (object.movable ? "地图上" : "已固定") : "背包中";
    label.append(make("strong", "", object.name), make("small", "", `${location} · ${object.width} × ${object.height} 格`));
    if (object.description) label.append(make("small", "", object.description));
    button.append(icon, label);
    button.addEventListener("click", () => selectObject(object.object_id));
    item.append(button);
    return item;
  }));
}

function selectObject(id) {
  if (!ready()) return;
  selectedId = selectedId === id ? null : id;
  renderPreview(null);
  const object = selectedObject();
  for (const button of el("world-objects").querySelectorAll("button")) {
    button.setAttribute("aria-pressed", String(button.dataset.objectId === selectedId));
  }
  for (const shape of el("map-objects").children) {
    shape.classList.toggle("selected", shape.dataset.objectId === selectedId);
  }
  if (object) say(`已选${object.name}，点地图摆放。`);
  else say("点地图移动角色。");
  renderControls();
}

function drawHistory() {
  const recent = [...game.history].reverse();
  el("journal-empty").hidden = recent.length > 0;
  el("world-history").replaceChildren(...recent.slice(0, 6).map(entry => {
    const item = make("li", "", entry.result.fact);
    if (entry.action === "craft" && entry.result.npc_dialogue) item.append(make("small", "", entry.result.npc_dialogue));
    if (entry.action === "craft" && entry.provider?.mode === "maas") {
      item.append(make("small", "", `华为云 MaaS · ${entry.provider.model}`));
    }
    return item;
  }));
  const dialogue = recent.find(entry => entry.npc_id === "npc_informant" && entry.result.npc_dialogue)?.result.npc_dialogue;
  el("world-reply").hidden = !dialogue;
  el("world-reply").textContent = dialogue || "";
}

function render(data, selectId = null) {
  if (game?.game_id === data.game_id && game.revision > data.revision) return;
  if (game?.game_id !== data.game_id) {
    selectedId = null;
    el("world-idea").value = "";
    el("world-dialogue").value = "";
  }
  game = data;
  lastGame = data.game_id;
  writeStorage("localStorage", lastGameKey, lastGame);
  el("world-save-id").value = lastGame;
  if (selectId) selectedId = selectId;
  if (!selectedObject()) selectedId = null;
  renderPreview(null);
  drawMap();
  drawInventory();
  drawHistory();
  renderControls();
}

async function api(path, body) {
  const headers = localPlay ? { "X-YourWorld-Local-Play": "1" } : { "X-Demo-Token": token.value };
  if (body) headers["Content-Type"] = "application/json";
  const response = await fetch(apiRoot + path, { method: body ? "POST" : "GET", mode: "same-origin", headers, body: body ? JSON.stringify(body) : undefined });
  const data = await response.json();
  if (!response.ok) {
    throw Object.assign(new Error(data.error?.message || "请求未完成。"), {
      status: response.status, code: data.error?.code,
    });
  }
  return data;
}

async function loadMode() {
  mode = await api("/config");
  el("world-mode").textContent = localPlay ? `本机试玩 · ${mode.label}` : mode.label;
}

function gamePath(id) {
  return `/games/${encodeURIComponent(id)}?player_id=${playerId}`;
}

function tokenReady() {
  if (localPlay || token.value) return true;
  el("world-connection").open = true;
  token.focus();
  say("请输入演示口令。");
  return false;
}

async function loadGame(id) {
  if (busy || !tokenReady()) return;
  if (!uuidPattern.test(id || "")) {
    say("请输入有效的局编号。");
    return;
  }
  if (pending && pending.body.game_id !== id) {
    say("请先确认上次操作。");
    return;
  }
  busy = true;
  renderControls();
  say("正在读取存档…");
  try {
    await loadMode();
    render(await api(gamePath(id)));
    el("world-connection").open = false;
    say(pending ? "已读回本局。请确认上次操作的结果。" : "已读回本局。");
  } catch (error) {
    if (error.status === 401) el("world-connection").open = true;
    say(error.code === "GAME_MODE_MISMATCH" ? `${error.message} 请在当前模式开局，或切回原模式读档。` : error.status ? error.message : "读取失败，请重试。");
  } finally {
    busy = false;
    renderControls();
  }
}

async function submit(operation) {
  if (busy || !tokenReady()) return;
  const { path, body } = operation;
  const retrying = pending === operation;
  const creating = path === "/games";
  busy = true;
  renderControls();
  say(creating ? "正在开局…" : body.action === "craft" ? "正在生成物件…" : "正在确认操作…");
  try {
    if (creating || !mode) await loadMode();
    rememberPending(operation);
    const data = await api(path, body);
    rememberPending(null);
    const objectId = body.action === "craft" && data.result?.outcome === "APPLIED" ? data.result.object_id : null;
    render(data, objectId);
    if (creating) {
      el("world-connection").open = false;
      say("已开局。看看右侧材料，写下你的构想。");
    } else {
      if (body.action === "craft" && objectId) el("world-idea").value = "";
      if (body.action === "talk") el("world-dialogue").value = "";
      if (retrying) {
        // A replay can carry an older snapshot than the current saved game.
        try { render(await api(gamePath(body.game_id))); } catch { /* Keep the confirmed snapshot. */ }
      }
      say(objectId ? `${data.result.fact} 点地图摆放物件。` : data.result.fact);
    }
  } catch (error) {
    const modelFailed = modelFailuresBeforeCommit.has(error.code);
    const rejected = error.status >= 400 && error.status < 500;
    if ((modelFailed || rejected) && !(retrying && error.status === 401)) rememberPending(null);
    if (error.status === 401) el("world-connection").open = true;
    if (error.status === 409 && !creating) {
      try { render(await api(gamePath(body.game_id))); } catch { /* Let the player read the save again. */ }
    }
    let message = error.status ? error.message : "连接中断。";
    if (modelFailed) message += " 可以修改输入后再试。";
    if (error.code === "GAME_MODE_MISMATCH") message += " 请在当前模式开局，或切回原模式读档。";
    say(pending ? `${message} 请用“确认上次操作”继续。` : message);
  } finally {
    busy = false;
    renderControls();
  }
}

function startGame() {
  if (busy || pending || !tokenReady()) return;
  submit({ path: "/games", body: { game_id: crypto.randomUUID(), player_id: playerId } });
}

function act(action, fields) {
  if (!ready()) return;
  submit({ path: "/actions", body: {
    game_id: game.game_id, player_id: playerId, request_id: crypto.randomUUID(), expected_revision: game.revision, action, ...fields,
  } });
}

function boardPoint(event, step) {
  const bounds = board.getBoundingClientRect();
  const x = (event.clientX - bounds.left - board.clientLeft) * game.state.width / board.clientWidth;
  const y = (event.clientY - bounds.top - board.clientTop) * game.state.height / board.clientHeight;
  return {
    x: Math.floor(Math.max(0, Math.min(game.state.width - 0.01, x))) + step,
    y: Math.floor(Math.max(0, Math.min(game.state.height - 0.01, y))) + step,
  };
}

function usePoint(point) {
  const object = selectedObject();
  if (object) act("place", { object_id: object.object_id, ...point });
  else act("move_player", point);
}

board.addEventListener("pointermove", event => {
  if (ready() && selectedObject() && event.pointerType !== "touch") renderPreview(boardPoint(event, 0));
});
board.addEventListener("pointerleave", () => renderPreview(null));
board.addEventListener("click", event => {
  if (ready()) usePoint(boardPoint(event, selectedObject() ? 0 : 0.5));
});
board.addEventListener("keydown", event => {
  if (!ready()) return;
  const arrows = { ArrowLeft: [-1, 0], ArrowUp: [0, -1], ArrowRight: [1, 0], ArrowDown: [0, 1] };
  const object = selectedObject();
  if (event.key === "Escape" && object) selectObject(null);
  if (event.key === "Enter" && object && previewPoint) {
    event.preventDefault();
    usePoint(previewPoint);
  }
  if (!arrows[event.key]) return;
  event.preventDefault();
  const [dx, dy] = arrows[event.key];
  const { player, width, height } = game.state;
  const origin = object ? previewPoint || (object.location === "map" ? object : { x: Math.floor(player.x), y: Math.floor(player.y) }) : player;
  const x = Math.max(0, Math.min(width - 0.5, origin.x + dx));
  const y = Math.max(0, Math.min(height - 0.5, origin.y + dy));
  if (object) renderPreview({ x, y });
  else usePoint({ x, y });
});

el("world-connect-form").addEventListener("submit", event => { event.preventDefault(); startGame(); });
el("world-load-form").addEventListener("submit", event => { event.preventDefault(); loadGame(el("world-save-id").value.trim()); });
el("world-resume").addEventListener("click", () => loadGame(lastGame));
el("world-restart").addEventListener("click", startGame);
el("world-retry").addEventListener("click", () => { if (pending) submit(pending); });
el("world-map-focus").addEventListener("click", () => board.focus());
el("world-deselect").addEventListener("click", () => selectObject(null));
el("world-pick").addEventListener("click", () => {
  const object = selectedObject();
  if (object) act("pick_up", { object_id: object.object_id });
});
el("world-craft-form").addEventListener("submit", event => {
  event.preventDefault();
  const player_input = el("world-idea").value.trim();
  if (player_input) act("craft", { player_input });
});
el("world-talk-form").addEventListener("submit", event => {
  event.preventDefault();
  const player_input = el("world-dialogue").value.trim();
  if (player_input) act("talk", { npc_id: "npc_informant", player_input });
});

if (lastGame) el("world-save-id").value = lastGame;
if (localPlay) {
  token.disabled = true;
  el("world-mode").textContent = "本机试玩";
}
if (pending) say(localPlay ? "发现未确认的操作。点“确认上次操作”继续。" : "发现未确认的操作。输入演示口令，再点“确认上次操作”。");
else if (lastGame) say(localPlay ? "发现上一局，可直接读回存档。" : "发现上一局。输入演示口令后可读回本局。");
else if (localPlay) say("可以直接开局或读取存档。");
renderControls();
