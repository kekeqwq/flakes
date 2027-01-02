import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const [, , pi, overridesFile, catalogFile] = process.argv;
const core = pathToFileURL(join(pi, "dist/core/")).href;
const { SettingsManager } = await import(core + "settings-manager.js");
const { shouldCompact, prepareCompaction, DEFAULT_COMPACTION_SETTINGS } =
  await import(core + "compaction/compaction.js");
const { formatFileOperations } = await import(core + "compaction/utils.js");
const modelOverrides = JSON.parse(await readFile(overridesFile));
const { muse, titan } = JSON.parse(await readFile(catalogFile));
const settings = SettingsManager.inMemory({ compaction: { modelOverrides } });
assert.equal(DEFAULT_COMPACTION_SETTINGS.keepRecentTokens, 12288);
assert.equal(settings.getCompactionSettings().keepRecentTokens, 12288);
assert.equal(
  SettingsManager.inMemory({
    compaction: { keepRecentTokens: 16000 },
  }).getCompactionSettings().keepRecentTokens,
  16000,
);
const contextWindow = 219000;
const handoffEstimate = 180000;
const denseMuse = [
  muse,
  "HauhauCS/Muse-Glimmer-1.5-30B-Uncensored-HauhauCS-Aggressive",
  "nokeepai/Muse-Glimmer-1.5-30B-Unbound",
];
const managed = ["qwen4-titan", "unsloth/Qwen4", titan, ...denseMuse];
assert.deepEqual(
  Object.keys(modelOverrides).sort(),
  managed.map((id) => `strata/${id}`).sort(),
);
for (const id of managed) {
  const compaction = settings.getCompactionSettings({ provider: "strata", id });
  assert.equal(
    compaction.reserveTokens,
    denseMuse.includes(id) ? 49152 : 32768,
    id,
  );
  assert.equal(compaction.keepRecentTokens, 12288, id);
  assert.equal(
    shouldCompact(
      contextWindow - compaction.reserveTokens,
      contextWindow,
      compaction,
    ),
    false,
    id,
  );
  assert.equal(
    shouldCompact(handoffEstimate, contextWindow, compaction),
    denseMuse.includes(id),
    id,
  );
  assert.equal(shouldCompact(200000, contextWindow, compaction), true, id);
}
assert.deepEqual(
  settings.getCompactionSettings({ provider: "other", id: muse }),
  SettingsManager.inMemory().getCompactionSettings(),
);

// Replay a synthetic handoff through real SDK compaction, never real sessions or providers.
const home = await mkdtemp(join(tmpdir(), "pi-muse-compact-"));
const priorEnv = process.env;
const priorFetch = globalThis.fetch;
const origin = "https://pc.tail5e192.ts.net";
const fakeOther = "https://other.example.invalid";
const requests = [];
const marker = "checkpoint BLUEBELL-4471";
const sessions = [];
let summaryOutput = marker;
let summaryStop = "stop";
let prefixOutput = "Prefix checkpoint";
process.env = {
  PATH: priorEnv.PATH,
  HOME: home,
  PI_CODING_AGENT_DIR: home,
  PI_OFFLINE: "1",
};
globalThis.fetch = async (url, options) => {
  assert.ok(
    [origin, fakeOther].some(
      (base) => String(url) === `${base}/v1/chat/completions`,
    ),
    String(url),
  );
  const req = JSON.parse(options.body);
  const last = req.messages.at(-1).content;
  const prefix = JSON.stringify(last).includes("# Conversation");
  const summary = prefix || JSON.stringify(last).includes("<conversation>");
  requests.push({ req, summary, url: String(url) });
  const chunk = {
    id: "synthetic",
    created: 1,
    model: req.model,
    object: "chat.completion.chunk",
  };
  const parts = [
    {
      delta: {
        role: "assistant",
        content: prefix ? prefixOutput : summary ? summaryOutput : "OK",
      },
      finish_reason: null,
    },
    { delta: {}, finish_reason: summary ? summaryStop : "stop" },
  ];
  return new Response(
    parts
      .map(
        (p) =>
          `data: ${JSON.stringify({ ...chunk, choices: [{ index: 0, ...p }] })}\n\n`,
      )
      .join("") + "data: [DONE]\n\n",
    { headers: { "content-type": "text/event-stream" } },
  );
};

try {
  const { createAgentSessionServices, createAgentSessionFromServices } =
    await import(core + "agent-session-services.js");
  const { SessionManager } = await import(core + "session-manager.js");
  const sharedModel = {
    contextWindow,
    maxTokens: contextWindow,
    reasoning: true,
    compat: {
      supportsReasoningEffort: false,
      maxTokensField: "max_tokens",
      thinkingFormat: "chat-template",
      chatTemplateKwargs: {
        enable_thinking: { $var: "thinking.enabled" },
        reasoning_effort: { $var: "thinking.effort" },
      },
    },
  };
  const provider = (baseUrl) => ({
    baseUrl: baseUrl + "/v1",
    api: "openai-completions",
    apiKey: "test-only",
    models: [
      { ...sharedModel, id: muse },
      { ...sharedModel, id: titan },
    ],
  });
  await writeFile(
    join(home, "models.json"),
    JSON.stringify({
      providers: { strata: provider(origin), other: provider(fakeOther) },
    }),
  );
  const inventory = {
    readFiles: Array.from(
      { length: 683 },
      (_, i) => `/synthetic/archive/read/${i}.log`,
    ),
    modifiedFiles: Array.from(
      { length: 504 },
      (_, i) => `/synthetic/archive/write/${i}.py`,
    ),
  };
  const fileSuffix = formatFileOperations(
    inventory.readFiles,
    inventory.modifiedFiles,
  );
  const priorText = `PRIOR-CONSTRAINT\n${"previous progress ".repeat(4200)}\nPRIOR-END`;
  const original = priorText + fileSuffix;
  async function open({
    select = "strata",
    id = muse,
    large = false,
    inherited = false,
    singleTurn = false,
  } = {}) {
    const sessionManager = SessionManager.inMemory(home);
    const usage = {
      input: large ? handoffEstimate : 14000,
      output: 5,
      cacheRead: 0,
      cacheWrite: 0,
      totalTokens: large ? handoffEstimate + 5 : 14005,
      cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 },
    };
    // Previous model's usage is near the screenshot's 82%; no private history is inspected.
    sessionManager.appendModelChange("other", titan);
    if (inherited)
      sessionManager.appendCompaction(original, null, 180000, inventory);
    // Pi skips stale assistant usage at/before the last compaction timestamp.
    const afterCheckpoint = Date.now();
    for (let i = 0; i < (singleTurn ? 1 : 8); i++) {
      sessionManager.appendMessage({
        role: "user",
        content:
          `Record ${i}: ${i === 0 ? marker : "ordinary"}\n` +
          "blaze wheat 17 lake ".repeat(large ? 5000 : 1000),
        timestamp: afterCheckpoint + 10 + i * 2,
      });
      sessionManager.appendMessage({
        role: "assistant",
        content: singleTurn
          ? [
              {
                type: "toolCall",
                name: "edit",
                id: "sample",
                arguments: {
                  path: "/synthetic/current.py",
                  content: "X".repeat(70000) + "TOOL-TAIL",
                },
              },
            ]
          : [{ type: "text", text: "Noted" }],
        api: "openai-completions",
        provider: "other",
        model: titan,
        usage,
        stopReason: singleTurn ? "toolUse" : "stop",
        timestamp: afterCheckpoint + 11 + i * 2,
      });
      if (singleTurn) {
        sessionManager.appendMessage({
          role: "toolResult",
          toolCallId: "sample",
          toolName: "edit",
          isError: false,
          content: [{ type: "text", text: "Edit succeeded" }],
          timestamp: afterCheckpoint + 12,
        });
        sessionManager.appendMessage({
          role: "assistant",
          content: [{ type: "text", text: "Recent tail " + "Y".repeat(40000) }],
          api: "openai-completions",
          provider: "other",
          model: titan,
          usage,
          stopReason: "stop",
          timestamp: afterCheckpoint + 13,
        });
        sessionManager.appendMessage({
          role: "assistant",
          content: [
            { type: "text", text: "Recent continuation " + "Z".repeat(13000) },
          ],
          api: "openai-completions",
          provider: "other",
          model: titan,
          usage,
          stopReason: "stop",
          timestamp: afterCheckpoint + 14,
        });
      }
    }
    const services = await createAgentSessionServices({
      cwd: home,
      agentDir: home,
      settingsManager: SettingsManager.inMemory({
        compaction: { modelOverrides },
      }),
      resourceLoaderOptions: { noExtensions: true },
    });
    assert.deepEqual(services.diagnostics, []);
    const { session } = await createAgentSessionFromServices({
      services,
      sessionManager,
      model: services.modelRuntime.getModel("other", titan),
      thinkingLevel: "medium",
    });
    sessions.push(session);
    await session.bindExtensions({ mode: "print" });
    await session.setModel(services.modelRuntime.getModel(select, id));
    session.setThinkingLevel("medium");
    assert.equal(session.thinkingLevel, "medium");
    return { session, sessionManager };
  }
  const summaries = () => requests.filter((r) => r.summary);
  const checkpoints = (manager) =>
    manager.getBranch().filter((entry) => entry.type === "compaction");
  const assertMuseSummary = ({ req, url }) => {
    assert.equal(url, origin + "/v1/chat/completions");
    assert.equal(req.model, muse);
    assert.equal(req.chat_template_kwargs.reasoning_effort, "low");
    assert.equal(req.reasoning_budget_tokens, 2048);
    assert.ok(req.max_tokens > 0 && req.max_tokens <= 16384);
    assert.ok(!req.tools?.length && !req.functions?.length);
    assert.ok(JSON.stringify(req.messages).includes(marker));
  };

  const manual = await open();
  summaryStop = "length";
  await assert.rejects(manual.session.compact(), /incomplete/);
  assert.equal(checkpoints(manual.sessionManager).length, 0);
  summaryStop = "stop";
  summaryOutput = "   ";
  await assert.rejects(manual.session.compact(), /empty summary/);
  assert.equal(checkpoints(manual.sessionManager).length, 0);
  summaryOutput = marker;
  await manual.session.compact();
  assertMuseSummary(summaries().at(-1));
  assert.ok(checkpoints(manual.sessionManager)[0]?.summary.includes(marker));
  assert.equal(manual.session.thinkingLevel, "medium");

  // Project a legacy checkpoint without changing the session or interpreting
  // arbitrary XML, unverified file lists, or extension-provided summaries.
  for (const [details, hook, expected] of [
    [inventory, false, priorText],
    [inventory, true, original],
    [undefined, false, original],
    [{ ...inventory, modifiedFiles: [] }, false, original],
  ]) {
    const history = SessionManager.inMemory(home);
    history.appendCompaction(original, null, 180000, details, hook);
    assert.equal(
      history.buildSessionProjection().messages[0].summary,
      expected,
    );
    assert.equal(checkpoints(history)[0].summary, original);
  }
  const folded = await open({ inherited: true, singleTurn: true });
  const prepared = prepareCompaction(
    folded.sessionManager.getBranch(),
    settings.getCompactionSettings(),
  );
  assert.ok(
    prepared.isSplitTurn &&
      !prepared.messagesToSummarize.length &&
      prepared.turnPrefixMessages.length,
  );
  assert.equal(prepared.previousSummary, priorText);
  const beforeFold = summaries().length;
  const result = await folded.session.compact("Focus on BLUEBELL");
  assert.equal(summaries().length, beforeFold + 1);
  const prompt = JSON.stringify(summaries().at(-1).req.messages);
  for (const needle of [
    "PRIOR-CONSTRAINT",
    "PRIOR-END",
    "Focus on BLUEBELL",
    "3000 characters",
    "Edit succeeded",
    "characters truncated",
  ])
    assert.ok(prompt.includes(needle), needle);
  assert.doesNotMatch(
    prompt,
    /PRESERVE all existing|synthetic\/archive|TOOL-TAIL|Recent continuation/,
  );
  assert.equal(result.summary, marker);
  const [originalEntry, newEntry] = checkpoints(folded.sessionManager);
  assert.equal(originalEntry.summary, original);
  assert.equal(newEntry.details.readFiles.length, 683);
  assert.equal(newEntry.details.modifiedFiles.length, 505);
  assert.ok(newEntry.details.modifiedFiles.includes("/synthetic/current.py"));
  assert.ok(
    JSON.stringify(folded.session.messages).includes("Recent continuation"),
  );
  assert.ok(
    JSON.stringify(folded.sessionManager.getBranch()).includes("TOOL-TAIL"),
  );
  assert.doesNotMatch(
    JSON.stringify(folded.session.messages),
    /synthetic\/archive|PRIOR-END|TOOL-TAIL/,
  );

  const tooLong = await open();
  summaryOutput = "超".repeat(12001);
  await assert.rejects(tooLong.session.compact(), /12000 characters/);
  assert.equal(checkpoints(tooLong.sessionManager).length, 0);
  summaryOutput = marker;
  const split = await open();
  const prior = split.sessionManager
    .getBranch()
    .filter((e) => e.type === "message")
    .at(-1).message;
  split.sessionManager.appendMessage({
    role: "user",
    content: "Split request",
    timestamp: 30,
  });
  for (let i = 0; i < 3; i++)
    split.sessionManager.appendMessage({
      ...prior,
      content: [{ type: "text", text: "step " + i + " " + "m".repeat(30000) }],
      timestamp: 31 + i,
    });
  prefixOutput = "  ";
  await assert.rejects(split.session.compact(), /empty summary/);
  assert.equal(checkpoints(split.sessionManager).length, 0);
  prefixOutput = "Prefix checkpoint";
  const combined = await split.session.compact();
  assert.ok(
    combined.summary.includes(marker) &&
      combined.summary.includes(prefixOutput),
  );
  assert.match(
    JSON.stringify(summaries().at(-1).req.messages),
    /1200 characters/,
  );

  const automatic = await open({ large: true, inherited: true });
  const start = requests.length;
  await automatic.session.prompt("Continue from the checkpoint");
  assert.ok(
    checkpoints(automatic.sessionManager)[1]?.summary.includes(marker),
    "automatic handoff compaction",
  );
  const calls = requests.slice(start);
  assertMuseSummary(calls[0]);
  assert.match(JSON.stringify(calls[0].req.messages), /PRIOR-END/);
  assert.doesNotMatch(
    JSON.stringify(calls),
    /synthetic\/archive|<read-files>|<modified-files>/,
  );
  assert.equal(calls[0].summary, true);
  assert.equal(calls.at(-1).summary, false);
  assert.equal(
    calls.at(-1).req.chat_template_kwargs.reasoning_effort,
    "medium",
  );
  assert.equal(calls.at(-1).req.reasoning_budget_tokens, undefined);
  assert.ok(JSON.stringify(calls.at(-1).req.messages).includes(marker));
  assert.equal(automatic.session.messages.at(-1).stopReason, "stop");

  for (const target of [{ id: titan }, { select: "other" }]) {
    const other = await open(target);
    await other.session.compact();
    assert.equal(summaries().at(-1).req.reasoning_budget_tokens, undefined);
    assert.equal(
      summaries().at(-1).req.chat_template_kwargs.reasoning_effort,
      "medium",
    );
  }
  console.log(
    "Pi compaction: manual/auto, legacy projection, metadata, split turns, size guard, incomplete/empty rejection, Muse-only inference policy",
  );
} finally {
  for (const session of sessions) session.dispose();
  globalThis.fetch = priorFetch;
  process.env = priorEnv;
  await rm(home, { recursive: true, force: true });
}
