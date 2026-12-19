// Exercise two independent Pi runtimes and the real /strata handler. The only
// router is this in-memory fixture, including during the package install check.
import assert from "node:assert/strict";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const origin = "https://pc.tail5e192.ts.net";
const root = await mkdtemp(join(tmpdir(), "pi-strata-"));
const dist = pathToFileURL(join(process.argv[2], "dist/core/")).href;
const provider = "strata";
const titan = "unsloth/Qwen4";
const atomic = "AtomicChat-Qwen4";
const writes = [];
const errors = [];
const sessions = [];
let loaded = titan;
let loading = false;
let requests = 0;
let onPoll;
const originalFetch = globalThis.fetch;
globalThis.fetch = async (url, options = {}) => {
  requests++;
  const { origin: server, pathname } = new URL(url);
  assert.equal(server, origin);
  if (pathname === "/models/sse") return new Response(null, { status: 404 });
  if (pathname === "/models" && !options.method) {
    if (options.redirect === "error") {
      assert.equal(options.headers, undefined);
      await onPoll?.(options.signal);
    }
    return Response.json({
      data: [titan, atomic].map((id) => ({
        id,
        source: "preset",
        meta: { n_ctx: 219000 },
        architecture: { input_modalities: ["text", "image"] },
        status: {
          value: id !== loaded ? "unloaded" : loading ? "loading" : "loaded",
        },
      })),
    });
  }
  if (pathname === "/props")
    return Response.json({
      models_autoload: false,
      chat_template: "enable_thinking",
    });
  assert.equal(options.method, "POST");
  assert.ok(["/models/load", "/models/unload"].includes(pathname));
  const { model } = JSON.parse(options.body);
  writes.push([pathname, model]);
  if (pathname === "/models/unload") {
    assert.equal(loaded, model);
    loaded = undefined;
  } else {
    assert.equal(loaded, undefined);
    loaded = model;
  }
  return Response.json({});
};

// Never discover the caller's credentials, settings, extensions or sessions.
process.env = { PATH: process.env.PATH, HOME: root, PI_CODING_AGENT_DIR: root };
const { createAgentSessionServices, createAgentSessionFromServices } =
  await import(dist + "agent-session-services.js");
const { SessionManager } = await import(dist + "session-manager.js");
const { builtInExtensions } = await import(dist + "../extensions/index.js");
async function open({
  cloud,
  resume,
  legacy,
  url = origin,
  mode = "tui",
  reuse,
} = {}) {
  const agentDir = reuse ?? (await mkdtemp(join(root, "agent-")));
  await writeFile(
    join(agentDir, "auth.json"),
    JSON.stringify({
      [provider]: { type: "api_key", env: { STRATA_BASE_URL: url } },
      ...(cloud && { openai: { type: "api_key", key: "test-only" } }),
    }),
  );
  const services = await createAgentSessionServices({
    cwd: root,
    agentDir,
    resourceLoaderOptions: {
      extensionFactories: builtInExtensions,
      noExtensions: true,
      additionalExtensionPaths: ["builtin:strata"],
    },
  });
  const sessionManager = SessionManager.inMemory(root);
  if (resume) {
    sessionManager.appendModelChange(legacy ? "llama.cpp" : provider, resume);
    sessionManager.appendMessage({
      role: "user",
      content: "private",
      timestamp: Date.now(),
    });
  }
  const { session } = await createAgentSessionFromServices({
    services,
    sessionManager,
  });
  sessions.push(session);
  let target, status;
  await session.bindExtensions({
    mode,
    onError: (error) => errors.push(error.message),
    uiContext: {
      setStatus: (_, value) => {
        status = value;
      },
      notify: (message, level) => {
        if (level === "error") errors.push(message);
      },
      custom: (factory) =>
        new Promise((done) => {
          const view = factory(
            { requestRender() {} },
            { fg: (_, s) => s, bold: (s) => s },
            {},
            done,
          );
          view.showModels = async (_, models) => {
            const model = models.find((m) => m.id === target);
            target = undefined;
            return model ? { type: "model", model } : { type: "close" };
          };
          view.select = async (_, choices) => {
            assert.deepEqual(choices, ["Unload all and load", "Cancel"]);
            return choices[0];
          };
          view.progress = () => new Promise(() => {});
          view.updateProgress = () => {};
        }),
    },
  });
  const runner = session.extensionRunner;
  assert.ok(runner.getCommand("strata"));
  assert.ok(!runner.getCommand("llama"));
  return {
    agentDir,
    session,
    get status() {
      return status;
    },
    input: () => runner.emitInput("private", undefined, "interactive"),
    async select(id) {
      target = id;
      await session.prompt(id ? "/strata" : "/strata stop");
      assert.deepEqual(errors, []);
      assert.equal(loaded, id);
      if (id) assert.equal(session.model.id, id);
    },
  };
}

try {
  const { initTheme } = await import(
    dist + "../modes/interactive/theme/theme.js"
  );
  const { showLlamaUi } = await import(dist + "../extensions/llama/ui.js");
  initTheme("dark");
  const menus = [];
  await showLlamaUi(
    {
      ui: {
        custom: (create) =>
          new Promise((done) => {
            create(
              { requestRender() {} },
              { fg: (_, s) => s, bold: (s) => s },
              {},
              done,
            );
          }),
        notify: (error) => errors.push(error),
      },
    },
    async (ui) => {
      const rows = [
        { id: titan, owned_by: "strata", status: { value: "loaded" } },
        { id: atomic, owned_by: "strata", status: { value: "unloaded" } },
      ];
      for (const url of [origin, origin + ".example.org"]) {
        const choice = ui.showModels(url, rows);
        menus.push(ui.render(115).join("\n"));
        ui.handleInput("\x1b");
        await choice;
      }
    },
  );
  assert.deepEqual(errors, []);
  assert.match(menus[0], /Strata HIP/);
  assert.match(menus[0], /unsloth\/Qwen4/);
  assert.match(menus[0], /AtomicChat-Qwen4/);
  assert.doesNotMatch(menus[0], /llama\.cpp/);
  assert.doesNotMatch(menus[0], /Download model/);
  assert.match(menus[1], /Download model/);
  assert.doesNotMatch(menus[1], /Strata HIP/);

  const pc = await open();
  const mba = await open();
  for (const { session } of [pc, mba]) {
    assert.equal(session.model?.provider, provider);
    assert.equal(session.model?.id, titan);
    assert.equal(session.model.contextWindow, 219000);
    assert.equal(session.model.reasoning, true);
    assert.deepEqual(session.model.input, ["text", "image"]);
  }
  await mba.select(atomic);
  // Like --list-models: see the current worker, not the stale TITAN cache,
  // without depending on the interactive background timer.
  const reopened = await open({ reuse: pc.agentDir, mode: "print" });
  assert.equal(reopened.session.model.id, atomic);
  await Promise.all([pc.input(), mba.input()]);
  assert.equal(pc.session.model.id, atomic);
  assert.equal(mba.session.model.id, atomic);
  await pc.select(titan);
  await Promise.all([pc.input(), mba.input(), reopened.input()]);
  assert.equal(reopened.session.model.id, atomic); // no polling in print mode
  assert.equal(pc.session.model.id, titan);
  assert.equal(mba.session.model.id, titan);
  await pc.select(undefined);
  await mba.input();
  assert.match(mba.status, /stopped/);
  assert.equal(mba.session.model.id, titan);
  assert.deepEqual(writes, [
    ["/models/unload", titan],
    ["/models/load", atomic],
    ["/models/unload", atomic],
    ["/models/load", titan],
    ["/models/unload", titan],
  ]);

  const cold = await open();
  const resumed = await open({ cloud: true, resume: atomic });
  assert.equal(cold.session.model.provider, "unknown");
  assert.equal(resumed.session.model.provider, "unknown"); // no cloud fallback
  const old = await open({ cloud: true, resume: "qwen4-atomic", legacy: true });
  assert.equal(old.session.model.provider, "unknown");
  loaded = titan;
  loading = true;
  await cold.input();
  assert.equal(cold.session.model.provider, "unknown");
  assert.match(cold.status, /loading/);
  loading = false;
  await Promise.all([cold.input(), resumed.input(), old.input()]);
  assert.equal(old.session.model.provider, provider);
  assert.equal(old.session.model.id, titan);
  assert.equal(cold.session.model.id, loaded);
  assert.equal(resumed.session.model.id, loaded);

  const before = requests;
  const cloud = await open({ cloud: true });
  assert.equal(cloud.session.model.provider, "openai");
  await cloud.input();
  const other = await open({ url: origin + ".example.org" });
  await other.input();
  process.env.PI_OFFLINE = "1";
  const offline = await open();
  await offline.input();
  delete process.env.PI_OFFLINE;
  assert.equal(requests, before);

  // An active turn, a manual cloud selection, or shutdown wins over a late response.
  Object.defineProperty(pc.session, "isIdle", {
    configurable: true,
    value: false,
  });
  await pc.input();
  assert.equal(requests, before);
  delete pc.session.isIdle;
  onPoll = () => {
    Object.defineProperty(pc.session, "isIdle", {
      configurable: true,
      value: false,
    });
  };
  await pc.input();
  assert.equal(pc.session.model.id, titan);
  delete pc.session.isIdle;
  onPoll = () => {
    throw new Error("offline");
  };
  await pc.input();
  assert.equal(pc.session.model.id, titan);
  assert.match(pc.status, /unavailable/);
  loaded = atomic;
  onPoll = async () => {
    await resumed.session.setModel(cloud.session.model);
  };
  await resumed.input();
  assert.equal(resumed.session.model.provider, "openai");
  onPoll = async (signal) => {
    await pc.session.extensionRunner.emit({
      type: "session_shutdown",
      reason: "quit",
    });
    assert.ok(signal.aborted);
  };
  await pc.input();
  assert.equal(pc.session.model.id, titan);
  onPoll = undefined;
  assert.equal(writes.length, 5);
  assert.deepEqual(errors, []);
  console.log(
    "Pi /strata: two clients, cold discovery, both directions, stop, interrupted sync and cloud isolation passed",
  );
} finally {
  for (const session of sessions) {
    await session.extensionRunner.emit({
      type: "session_shutdown",
      reason: "quit",
    });
    session.dispose();
  }
  globalThis.fetch = originalFetch;
  await rm(root, { recursive: true, force: true });
}
