// Run the shipped world.js with controlled HTTP outcomes and a minimal DOM in Node.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { randomUUID } = require("node:crypto");

const source = fs.readFileSync(path.join(__dirname, "..", "frontend", "world.js"), "utf8");
const lastGameKey = "yourworld.world.lastGame";
const pendingKey = "yourworld.world.pending";

function storage() {
  const items = new Map();
  return {
    getItem: key => items.get(key) ?? null,
    setItem: (key, value) => items.set(key, value),
    removeItem: key => items.delete(key),
  };
}

function environment(fetch, { localPlay = false, lastGame } = {}) {
  const elements = new Map();
  const element = id => {
    if (!elements.has(id)) {
      elements.set(id, {
        value: "", dataset: {}, style: { setProperty() {} }, classList: { toggle() {} },
        disabled: false, required: id === "world-token", listeners: {},
        addEventListener(type, handler) { this.listeners[type] = handler; },
        replaceChildren() {}, setAttribute() {}, querySelectorAll: () => [],
      });
    }
    return elements.get(id);
  };
  const window = { localStorage: storage(), sessionStorage: storage() };
  if (lastGame) window.localStorage.setItem(lastGameKey, JSON.stringify(lastGame));
  const document = { getElementById: element, body: { dataset: localPlay ? { localPlay: "true" } : {} } };
  const context = vm.createContext({ document, window, fetch, crypto: { randomUUID } });
  vm.runInContext(source, context, { filename: "frontend/world.js" });
  if (!localPlay) element("world-token").value = "test-only";
  context.gameId = randomUUID();
  const run = code => vm.runInContext(code, context);
  run(`game = {game_id: gameId, revision: 0, game_status: "ACTIVE", state: {objects: []}};
    mode = {mode: "maas"};`);
  return { context, window, element, run };
}

function response(status, data) {
  return { status, ok: status < 400, json: async () => data };
}

function request(app) {
  app.context.requestId = randomUUID();
  return app.run(`submit({path: "/actions", body: {game_id: gameId, player_id: playerId,
    request_id: requestId, expected_revision: 0, action: "craft", player_input: "一件测试物件"}})`);
}

async function main() {
  for (const [status, code] of [[504, "MODEL_TIMEOUT"], [502, "MODEL_OUTPUT_INVALID"], [503, "WORLD_MODEL_UNAVAILABLE"]]) {
    const app = environment(async () => response(status, {error: {code, message: "模型请求未提交", retryable: true}}));
    await request(app);
    assert.equal(app.window.sessionStorage.getItem(pendingKey), null, code);
    assert.equal(app.element("world-retry").hidden, true, code);
    assert.equal(app.element("world-idea").disabled, false, code);
    assert.match(app.element("world-notice").textContent, /可以修改输入后再试/);
  }

  const uncertainResponses = [
    () => { throw new Error("response lost"); },
    () => response(503, {error: {code: "DEPENDENCY_UNAVAILABLE", retryable: true}}),
    () => response(500, {error: {code: "INTERNAL_ERROR", retryable: false}}),
  ];
  for (const uncertain of uncertainResponses) {
    const bodies = [];
    const app = environment(async (url, options) => {
      bodies.push(options.body);
      if (bodies.length === 1) return uncertain();
      return response(502, {error: {code: "MODEL_OUTPUT_INVALID", message: "模型结果无效"}});
    });
    await request(app);
    assert.equal(JSON.parse(app.window.sessionStorage.getItem(pendingKey)).body.request_id, app.context.requestId);
    assert.equal(app.element("world-idea").disabled, true);
    assert.equal(app.element("world-retry").hidden, false);
    await app.run("submit(pending)");
    assert.equal(bodies.length, 2);
    assert.equal(bodies[0], bodies[1]);
    assert.equal(app.window.sessionStorage.getItem(pendingKey), null);
  }

  for (const localPlay of [false, true]) {
    const requests = [];
    const savedGame = randomUUID();
    const app = environment(async (url, options) => {
      requests.push({ url, ...options });
      return response(200, url.endsWith("/config") ? {label: "规则试玩"} : {});
    }, { localPlay, lastGame: savedGame });
    app.run("render = () => {}");
    const tokenInput = app.element("world-token");
    assert.equal(tokenInput.disabled, localPlay);
    assert.equal(tokenInput.required, true);
    assert.equal(tokenInput.value, localPlay ? "" : "test-only");
    assert.equal(app.element("world-resume").hidden, false);
    assert.ok(tokenInput.disabled || tokenInput.value, "required validation must permit the form submission");
    app.element("world-connect-form").listeners.submit({preventDefault() {}});
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(requests.map(({ url, method }) => [url, method]), [
      ["/api/v1/world/config", "GET"], ["/api/v1/world/games", "POST"],
    ]);
    assert.match(app.element("world-notice").textContent, /已开局/);
    if (localPlay) {
      app.element("world-resume").listeners.click();
      await new Promise(resolve => setImmediate(resolve));
      assert.equal(requests.at(-1).url, `/api/v1/world/games/${savedGame}?player_id=player_demo_01`);
      assert.match(app.element("world-notice").textContent, /已读回本局/);
    }
    for (const { headers, mode } of requests) {
      assert.equal(mode, "same-origin");
      assert.equal(headers["X-YourWorld-Local-Play"], localPlay ? "1" : undefined);
      assert.equal(headers["X-Demo-Token"], localPlay ? undefined : "test-only");
    }
  }
  console.log(JSON.stringify({passed: true, cases: 8, kind: "world.js VM with scripted HTTP outcomes"}));
}

main().catch(error => { console.error(error); process.exitCode = 1; });
