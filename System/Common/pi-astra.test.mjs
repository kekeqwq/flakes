// Exercise Pi's packaged provider up to the transport boundary, without a login.
import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
const [root, extension, footer] = process.argv.slice(2);
const home = await mkdtemp(join(tmpdir(), "astra-"));
process.env = {
  PATH: process.env.PATH,
  HOME: home,
  PI_CODING_AGENT_DIR: home,
  PI_OFFLINE: "1",
};
globalThis.fetch = () => {
  throw Error("unexpected fetch");
};
try {
  const ai = join(root, "../pi-ai/dist");
  const { getSupportedThinkingLevels, clampThinkingLevel } = await import(
    join(ai, "models.js")
  );
  const { streamSimple } = await import(
    join(ai, "api/openai-codex-responses.js")
  );
  const { loadExtensions } = await import(
    join(root, "dist/core/extensions/loader.js")
  );
  const {
    errors,
    extensions: [ext],
    runtime,
  } = await loadExtensions([resolve(extension)], home);
  assert.deepEqual(errors, []);
  const model = {
    id: "gpt-6.3-astra",
    name: "Astra",
    provider: "openai-codex-account-2",
    api: "openai-codex-responses",
    baseUrl: "https://chatgpt.com/backend-api",
    reasoning: true,
    thinkingLevelMap: { off: null, minimal: "low", xhigh: "xhigh", max: "max" },
    compat: { supportsMidConvoEffort: true },
    input: ["text"],
    contextWindow: 200000,
    maxTokens: 16384,
    cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
  };
  for (const provider of [
    "openai-codex",
    ...[2, 3, 4].map((i) => `openai-codex-account-${i}`),
  ])
    assert.deepEqual(
      getSupportedThinkingLevels({ ...model, provider }).slice(-2),
      ["ultra", "persistent"],
    );
  const { createAgentSession } = await import(join(root, "dist/core/sdk.js"));
  const { SessionManager } = await import(
    join(root, "dist/core/session-manager.js")
  );
  const { createAgentSessionServices, createAgentSessionFromServices } =
    await import(join(root, "dist/core/agent-session-services.js"));
  const { createAssistantMessageEventStream } = await import(
    join(ai, "utils/event-stream.js")
  );
  const services = await createAgentSessionServices({
    cwd: home,
    agentDir: home,
    resourceLoaderOptions: {
      noExtensions: true,
      additionalExtensionPaths: [resolve(extension)],
    },
  });
  assert.deepEqual(services.diagnostics, []);
  const { session } = await createAgentSessionFromServices({
    services,
    sessionManager: SessionManager.inMemory(home),
    model,
  });
  services.modelRuntime.hasConfiguredAuth = (provider) =>
    provider === model.provider;
  let declared;
  services.modelRuntime.streamSimple = (_, context) => {
    declared = JSON.stringify(context).includes('"name":"astra_review"');
    const stream = createAssistantMessageEventStream();
    stream.push({
      type: "done",
      reason: "stop",
      message: {
        role: "assistant",
        model: model.id,
        provider: model.provider,
        api: model.api,
        content: [{ type: "text", text: "ok" }],
        stopReason: "stop",
        usage: {
          input: 1,
          output: 1,
          totalTokens: 2,
          cacheRead: 0,
          cacheWrite: 0,
          cost: { total: 0 },
        },
        timestamp: Date.now(),
      },
    });
    return stream;
  };
  const notices = [];
  try {
    await session.bindExtensions({
      mode: "tui",
      onError: (e) => notices.push(e.message),
      uiContext: { setStatus() {}, notify() {} },
    });
    assert.ok(session.extensionRunner.getCommand("fast"));
    assert.ok(
      session.getActiveToolNames().includes("astra_review"),
      session.getActiveToolNames().join(","),
    );
    for (const mode of ["max", "ultra", "persistent", "ultra"]) {
      session.setThinkingLevel(mode);
      await session.prompt("Synthetic test");
      assert.deepEqual(notices, []);
      assert.equal(
        declared,
        mode === "ultra",
        `${mode}: ${session.thinkingLevel} ${session.getActiveToolNames()}`,
      );
    }
    session.setThinkingLevel("ultra", { persist: true });
    assert.equal(session.thinkingLevel, "ultra");
    assert.equal(session.cycleThinkingLevel({ persist: true }), "persistent");
    await session.settingsManager.flush();
    const next = await createAgentSession({
      cwd: home,
      agentDir: home,
      sessionManager: SessionManager.inMemory(home),
      model,
    });
    try {
      assert.equal(next.session.thinkingLevel, "persistent");
    } finally {
      next.session.dispose();
    }
  } finally {
    session.dispose();
  }
  let branch = [],
    level = "persistent",
    speed;
  const ctx = {
    model,
    mode: "tui",
    sessionManager: { getBranch: () => branch },
    ui: {
      setStatus: (_, v) => {
        speed = v;
      },
      notify() {},
    },
    isIdle: () => true,
  };
  runtime.getThinkingLevel = () => level;
  runtime.appendEntry = (customType, data) =>
    branch.push({ type: "custom", customType, data });
  const emit = (name, event = {}) => ext.handlers.get(name)[0](event, ctx);
  const command = (args) => ext.commands.get("fast").handler(args, ctx);
  emit("session_start");
  assert.equal(speed, "Standard");
  await command("on");
  assert.match(speed, /Fast/);
  const loaded = await loadExtensions([resolve(footer)], home);
  assert.deepEqual(loaded.errors, []);
  let lines;
  loaded.runtime.getThinkingLevel = () => level;
  loaded.runtime.getSessionName = () => undefined;
  loaded.extensions[0].handlers.get("session_start")[0](
    {},
    {
      ...ctx,
      cwd: home,
      getContextUsage: () => undefined,
      ui: {
        setFooter(factory) {
          lines = factory(
            {},
            { fg: (_, text) => text },
            {
              onBranchChange() {},
              getGitBranch() {},
              getExtensionStatuses: () => new Map([["astra-speed", speed]]),
            },
          ).render(120);
        },
      },
    },
  );
  assert.equal(lines.length, 2);
  assert.match(lines[1], /gpt-6.3-astra • persistent • ⚡ Fast/);
  branch = [];
  emit("session_start");
  assert.match(speed, /Fast/);
  const options = {
    selectedTools: ["read", "astra_review"],
    hiddenTools: [],
    sections: {},
  };
  const loadout = ext.tools.get("astra_review").definition.prepareLoadout;
  const start = () =>
    emit("before_agent_start", { systemPromptOptions: options });
  start();
  assert.deepEqual(loadout().hiddenDeclarations, ["astra_review"]);
  assert.match(options.sections["astra-persistent"], /UTC/);
  const saved = branch.slice();
  const user = { role: "user", content: "fixture", timestamp: 1 };
  async function request(reasoning, previous) {
    let payload;
    const claims = {
      "https://api.openai.com/auth": { chatgpt_account_id: "fixture" },
    };
    const apiKey = `test.${Buffer.from(JSON.stringify(claims)).toString("base64")}.test`;
    const answer = await streamSimple(
      model,
      { messages: previous ? [user, previous, user] : [user] },
      {
        reasoning,
        apiKey,
        transport: "sse",
        onPayload(body) {
          payload = emit("before_provider_request", { payload: body }) ?? body;
          throw Error("fixture captured");
        },
      },
    ).result();
    assert.match(answer.errorMessage, /fixture captured/);
    return payload;
  }
  const body = await request(level);
  assert.equal(body.service_tier, "priority");
  assert.equal(body.reasoning.effort, "disabled");
  const previous = {
    role: "assistant",
    provider: model.provider,
    api: model.api,
    model: model.id,
    content: [{ type: "text", text: "ok" }],
    timestamp: 2,
    stopReason: "stop",
    providerThinkingLevel: "high",
    usage: { totalTokens: 12 },
  };
  const changed = await request(level, previous);
  assert.equal(changed.reasoning.effort, "high");
  assert.equal(
    changed.input.filter((i) => i.type === "configuration_update").at(-1)
      .reasoning.effort,
    "disabled",
  );
  level = "ultra";
  start();
  assert.equal(loadout(), undefined);
  assert.ok(!options.sections["astra-persistent"]);
  assert.equal((await request(level)).reasoning.effort, "xhigh");
  ctx.modelRegistry = {
    complete: async (m, c, o) => {
      assert.equal(m, model);
      assert.equal(c.messages.length, 1);
      assert.equal(c.messages[0].content, "check");
      assert.equal(c.tools, undefined);
      assert.equal(o.serviceTier, "priority");
      return {
        stopReason: "stop",
        content: [{ type: "text", text: "checked" }],
      };
    },
  };
  const review = () =>
    ext.tools
      .get("astra_review")
      .definition.execute(
        "test",
        { question: "check" },
        undefined,
        undefined,
        ctx,
      );
  assert.equal((await review()).content[0].text, "checked");
  await assert.rejects(review, /unavailable/);
  await command("");
  assert.equal((await request("max")).service_tier, undefined);
  branch = saved;
  emit("session_start");
  assert.match(speed, /Fast/);
  for (const diff of [
    { provider: "strata" },
    { provider: "openai" },
    { baseUrl: "https://fixture.invalid" },
    { id: "other" },
    { api: "openai-responses" },
  ]) {
    ctx.model = { ...model, ...diff };
    assert.equal(clampThinkingLevel(ctx.model, "persistent"), "max");
    assert.equal(emit("before_provider_request", { payload: body }), undefined);
    start();
    assert.equal(speed, undefined);
    await assert.rejects(review, /unavailable/);
  }
  ctx.model = model;
  branch = [];
  emit("session_start");
  assert.equal(speed, "Standard");
  options.selectedTools = [];
  start();
  assert.deepEqual(options.selectedTools, []);
  console.log(
    "Astra: native effort, mid-turn changes, Fast, aliases, resume, isolation and bounded review passed",
  );
} finally {
  await rm(home, { recursive: true, force: true });
}
