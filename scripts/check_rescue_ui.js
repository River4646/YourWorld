// Exercise the actual shipped browser script in Node's isolated DOM test double.
// This does not operate a browser or make HTTP/model requests.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const crypto = require("node:crypto");
const child = require("node:child_process");
const root = path.resolve(__dirname, "..");
const source = fs.readFileSync(path.join(root, "frontend/rescue.js"), "utf8");
const results = [];

class Element {
  constructor() {
    this.children = [];
    this.value = "";
    this.textContent = "";
    this.disabled = false;
    this.hidden = false;
    this.style = {};
    this.dataset = {};
    this.attributes = {};
    this.scrollHeight = 0;
    this.classList = {toggle: (name, value) => {this.attributes["class:" + name] = value;}};
  }
  append(...items) {this.children.push(...items);}
  replaceChildren(...items) {this.children = [...items];}
  setAttribute(name, value) {this.attributes[name] = value;}
  click() {return this.onclick && this.onclick();}
}

function storage(seed = {}) {
  const data = new Map(Object.entries(seed));
  return {getItem: key => data.get(key) ?? null, setItem: (key, value) => data.set(key, String(value)), removeItem: key => data.delete(key)};
}

function freshGame(id, revision = 0) {
  return {game_id: id, revision, turns_used: revision, turns_remaining: 3 - revision, game_status: "ACTIVE", state: {positions: {npc_blacksmith: "forge", npc_informant: "back_room", npc_guard_captain: "gate_post", witness: "back_room"}, guarantee_delivered: false, route: "NONE", events: []}, history: []};
}

function response(value, status = 200) {
  return {ok: status < 400, status, json: async () => value};
}

function environment(fetcher, saved = {}) {
  const elements = new Map();
  const get = id => {
    if (!elements.has(id)) elements.set(id, new Element());
    return elements.get(id);
  };
  get("turn-pips").children = [new Element(), new Element(), new Element()];
  const ids = ["npc_blacksmith", "npc_informant", "npc_guard_captain"];
  const choices = ids.map(id => Object.assign(new Element(), {dataset: {npc: id}}));
  const markers = ids.map(id => Object.assign(new Element(), {dataset: {mapNpc: id}}));
  const localStorage = storage(saved);
  const sessionStorage = storage();
  const context = vm.createContext({
    document: {
      body: {dataset: {}},
      getElementById: get,
      querySelector: selector => get(selector),
      querySelectorAll: selector => selector === "[data-npc]" ? choices : markers,
      createElement: () => new Element(),
      createTextNode: text => ({textContent: text}),
    },
    localStorage, sessionStorage,
    crypto: {randomUUID: () => crypto.randomUUID()},
    fetch: fetcher,
    console,
  });
  vm.runInContext(source, context, {filename: "frontend/rescue.js"});
  return {context, get, localStorage, markers, sessionStorage, run: code => vm.runInContext(code, context)};
}

const config = {mode: "stub", label: "本地规则演练 · 未接真实模型", model: "deterministic-rescue-stub"};

async function main() {
  // The slow response from A must not overwrite B, even if A says WON.
  const pending = new Map();
  const app = environment(async url => {
    if (url.endsWith("/config")) return response(config);
    return new Promise(resolve => pending.set(url.split("/").pop(), resolve));
  });
  const a = crypto.randomUUID();
  const b = crypto.randomUUID();
  const first = app.run(`loadGame(${JSON.stringify(a)})`);
  await new Promise(resolve => setImmediate(resolve));
  const second = app.run(`loadGame(${JSON.stringify(b)})`);
  await new Promise(resolve => setImmediate(resolve));
  pending.get(b)(response(freshGame(b)));
  await second;
  const stale = freshGame(a, 2);
  stale.game_status = "WON";
  stale.state.route = "FRONT_GATE";
  stale.state.positions.witness = "safe_front";
  pending.get(a)(response(stale));
  await first;
  assert.equal(app.run("game.game_id"), b);
  assert.equal(app.get("mission-title").textContent, "证人还藏在后房");
  assert.equal(app.get("witness-marker").attributes["aria-label"], "证人在后房");
  results.push({case_id: "OLD_GAME_RESPONSE", passed: true, expected: "A delayed WON response cannot replace current game B", actual_game_id: app.run("game.game_id")});

  // An older version from the same game must not undo a more recent position.
  const current = freshGame(b, 2);
  current.state.positions.npc_guard_captain = "lobby";
  app.context.sample = current;
  app.run("render(sample)");
  app.context.older = freshGame(b, 1);
  const accepted = app.run(`accept(older, generation, ${JSON.stringify(b)})`);
  assert.equal(accepted, false);
  assert.equal(app.run("game.revision"), 2);
  assert.equal(app.run("game.state.positions.npc_guard_captain"), "lobby");
  results.push({case_id: "OLD_REVISION_RESPONSE", passed: true, expected: "Old revision cannot move guard back or increase available turns", actual_revision: app.run("game.revision")});

  const met = freshGame(b, 1);
  met.state.positions.npc_blacksmith = "gate_post";
  app.context.met = met;
  app.run("render(met)");
  const [blacksmith, , guard] = app.markers;
  assert.equal(blacksmith.style.left, guard.style.left);
  assert.equal(blacksmith.style.top, guard.style.top);
  assert.equal(blacksmith.style.marginLeft, "-24px");
  assert.equal(guard.style.marginLeft, "24px");
  assert.match(blacksmith.attributes["aria-label"], /巴隆交谈，位于门岗/);
  assert.match(guard.attributes["aria-label"], /雷恩交谈，位于门岗/);
  assert.equal(app.get("map-fact").textContent, "证人在后房，巴隆在门岗，雷恩在门岗，薇拉在后房。");
  assert.equal(app.get("alley-route").attributes["class:active"], false);
  assert.equal(app.get("front-route").attributes["class:active"], false);
  app.run("render(sample)");
  assert.equal(blacksmith.style.marginLeft, "0px");
  assert.equal(guard.style.marginLeft, "0px");
  results.push({case_id: "ACTORS_SHARE_ROOM", passed: true, expected: "Two separately clickable markers show the same room without moving the guard or activating a route"});

  // A lost response keeps the exact request body/ID for a user-driven retry.
  const requests = [];
  const gid = crypto.randomUUID();
  let tries = 0;
  const retryApp = environment(async (url, options) => {
    if (url.endsWith("/config")) return response(config);
    if (!options.body) return response(freshGame(gid));
    const body = JSON.parse(options.body);
    requests.push(body);
    if (++tries === 1) throw new Error("controlled lost response");
    return response(freshGame(gid, 1));
  });
  retryApp.context.initial = freshGame(gid);
  retryApp.run("render(initial)");
  const turn = {game_id: gid, player_id: "player_demo_01", request_id: crypto.randomUUID(), expected_revision: 0, npc_id: "npc_blacksmith", player_input: "一段虚构的自由输入"};
  retryApp.context.turn = turn;
  await retryApp.run("submit(turn)");
  assert.equal(retryApp.get("retry").hidden, false);
  assert.equal(JSON.parse(retryApp.sessionStorage.getItem("yourworld.rescue.pending")).request_id, turn.request_id);
  await retryApp.run("submit(pending)");
  assert.deepEqual(requests[0], requests[1]);
  assert.equal(retryApp.sessionStorage.getItem("yourworld.rescue.pending"), null);
  assert.equal(retryApp.run("game.turns_used"), 1);
  results.push({case_id: "LOST_RESPONSE_RETRY", passed: true, expected: "Only an explicit retry reuses the exact original ID/body; one submitted turn", observed_request_ids: requests.map(item => item.request_id)});

  // A known conflict refreshes state but never automatically repeats the turn.
  let turnCalls = 0;
  const conflictApp = environment(async (url, options) => {
    if (options.body) {
      turnCalls++;
      return response({error: {code: "STATE_CONFLICT", message: "本局已更新"}}, 409);
    }
    return response(freshGame(gid, 1));
  });
  conflictApp.context.initial = freshGame(gid);
  conflictApp.context.turn = turn;
  conflictApp.run("render(initial)");
  await conflictApp.run("submit(turn)");
  assert.equal(turnCalls, 1);
  assert.equal(conflictApp.run("game.revision"), 1);
  assert.equal(conflictApp.sessionStorage.getItem("yourworld.rescue.pending"), null);
  results.push({case_id: "CONFLICT_NO_AUTO_REPLAY", passed: true, expected: "Conflict refreshes latest state, does not send another action", actual_turn_requests: turnCalls});

  const output = process.argv[2];
  const report = {
    test_kind: "actual rescue.js executed in isolated Node VM with DOM/fetch test doubles; not a browser/network/model run",
    code_commit: child.execFileSync("git", ["rev-parse", "HEAD"], {cwd: root, encoding: "utf8"}).trim(),
    script_sha256: crypto.createHash("sha256").update(fs.readFileSync(__filename)).digest("hex"),
    frontend_sha256: crypto.createHash("sha256").update(source).digest("hex"),
    passed: true, cases: results,
  };
  if (output) {
    fs.mkdirSync(path.dirname(path.resolve(output)), {recursive: true});
    fs.writeFileSync(output, JSON.stringify(report, null, 2) + "\n");
  }
  console.log(JSON.stringify({passed: true, cases: results.length}));
}

main().catch(error => {console.error(error.stack); process.exitCode = 1;});
