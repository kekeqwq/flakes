// Exercise two independent Pi runtimes and the real /llm handler. The only
// router is this in-memory fixture, including during the package install check.
import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const origin = "https://pc.tail5e192.ts.net";
const root = await mkdtemp(join(tmpdir(), "pi-strata-"));
const dist = pathToFileURL(join(process.argv[2], "dist/core/")).href;
const provider = "strata";
const ids = JSON.parse(
  await readFile(
    process.argv[3] ?? new URL("./pi-pc-models.json", import.meta.url),
  ),
);
const { titan, muse } = ids;
const catalog = Object.values(ids);
assert.deepEqual(Object.keys(ids).sort(), ["muse", "titan"]);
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
      data: catalog.map((id) => ({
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
  if (pathname === "/props") {
    const glimmer =
      new URL(url).searchParams.get("model") === muse && loaded === muse;
    return Response.json({
      models_autoload: false,
      chat_template: glimmer ? "reasoning_effort" : "enable_thinking",
      ...(glimmer && {
        chat_template_caps: {
          reasoning_effort_levels: ["low", "medium", "high", "xhigh"],
        },
      }),
    });
  }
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
  const { session, modelFallbackMessage } =
    await createAgentSessionFromServices({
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
  assert.ok(runner.getCommand("llm"));
  assert.ok(!runner.getCommand("strata"));
  assert.ok(!runner.getCommand("llama"));
  return {
    agentDir,
    session,
    modelFallbackMessage,
    get status() {
      return status;
    },
    input: () => runner.emitInput("private", undefined, "interactive"),
    async select(id) {
      target = id;
      await session.prompt(id ? "/llm" : "/llm stop");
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
      const rows = catalog.map((id) => ({
        id,
        source: "preset",
        status: { value: id === titan ? "loaded" : "unloaded" },
      }));
      for (const url of [origin, origin + ".example.org"]) {
        const choice = ui.showModels(url, rows);
        menus.push(ui.render(115).join("\n"));
        ui.handleInput("\x1b");
        await choice;
      }
    },
  );
  assert.deepEqual(errors, []);
  assert.match(menus[0], /PC · LLM/);
  for (const id of catalog) assert.ok(menus[0].includes(id), id);
  assert.doesNotMatch(menus[0], /llama\.cpp|Strata HIP|Download model/);
  assert.match(menus[1], /Download model/);
  assert.doesNotMatch(menus[1], /PC · LLM/);

  const pc = await open();
  const mba = await open();
  for (const { session } of [pc, mba]) {
    assert.equal(session.model?.provider, provider);
    assert.equal(session.model?.id, titan);
    assert.equal(session.model.contextWindow, 219000);
    assert.equal(session.model.reasoning, true);
    assert.deepEqual(session.model.input, ["text", "image"]);
  }
  await mba.select(muse);
  // Like --list-models: see the current worker, not the stale TITAN cache,
  // without depending on the interactive background timer.
  const reopened = await open({ reuse: pc.agentDir, mode: "print" });
  assert.equal(reopened.session.model.id, muse);
  // Retired Muse sessions must follow the loaded PC model, not a cloud default.
  const migrated = [];
  for (const id of [
    "HauhauCS/Muse-Glimmer-1.5-30B-Uncensored-HauhauCS-Aggressive",
    "nokeepai/Muse-Glimmer-1.5-30B-Unbound",
  ]) {
    const old = await open({ cloud: true, resume: id, mode: "print" });
    assert.equal(old.session.model.provider, provider);
    assert.equal(old.session.model.id, muse);
    assert.ok(old.modelFallbackMessage.includes(id));
    assert.ok(old.modelFallbackMessage.includes(muse));
    migrated.push(old);
  }
  await Promise.all([pc.input(), mba.input()]);
  assert.equal(pc.session.model.id, muse);
  assert.equal(mba.session.model.id, muse);
  for (const { session } of [pc, mba, reopened, ...migrated]) {
    assert.equal(session.model.compat.thinkingFormat, "chat-template");
    for (const level of ["low", "medium", "high", "xhigh"]) {
      assert.equal(session.model.thinkingLevelMap[level], level);
    }
  }
  await pc.select(titan);
  await Promise.all([pc.input(), mba.input(), reopened.input()]);
  assert.equal(reopened.session.model.id, muse); // no polling in print mode
  assert.equal(pc.session.model.id, titan);
  assert.equal(mba.session.model.id, titan);
  await pc.select(undefined);
  await mba.input();
  assert.match(mba.status, /stopped/);
  assert.equal(mba.session.model.id, titan);
  assert.deepEqual(writes, [
    ["/models/unload", titan],
    ["/models/load", muse],
    ["/models/unload", muse],
    ["/models/load", titan],
    ["/models/unload", titan],
  ]);

  const cold = await open();
  // Retired IDs in a recorded session must not select a cloud fallback.
  const resumed = await open({ cloud: true, resume: "AtomicChat-Qwen4" });
  assert.equal(cold.session.model.provider, "unknown");
  assert.equal(resumed.session.model.provider, "unknown"); // no cloud fallback
  const old = await open({ cloud: true, resume: "qwen4-titan", legacy: true });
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

  // If the PC is already serving a model, make a changed selection visible
  // on resume. Never pretend the live worker is an alias for a retired ID.
  const retired = await open({
    cloud: true,
    resume: "unsloth/NemoChonk-Nano-95B-A7B",
    mode: "print",
  });
  assert.equal(retired.session.model.id, titan);
  assert.match(retired.modelFallbackMessage, /NemoChonk-Nano/);
  assert.ok(retired.modelFallbackMessage.includes(titan));
  const same = await open({ cloud: true, resume: titan, mode: "print" });
  assert.equal(same.session.model.id, titan);
  assert.equal(same.modelFallbackMessage, undefined);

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
  loaded = muse;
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
    "Pi /llm: two models, two clients, cold discovery, stop, interrupted sync and cloud isolation passed",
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
