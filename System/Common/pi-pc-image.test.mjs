// Exercise the native Pi loadout and inspect the actual prompt sent to a mock chat provider.
import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const [distPath, source, catalog] = process.argv.slice(2);
const dist = pathToFileURL(join(distPath, "dist/core/")).href;
const root = await mkdtemp(join(tmpdir(), "pi-pc-image-"));
const env = process.env;
const fetchBefore = globalThis.fetch;
const origin = "https://pc.test.invalid";
const hint = "prefer the local Pi image model pc-image/qwen-image-2.1";
const warning = "MCP tools are only reachable";
const sessions = [];
let payload;
process.env = { PATH: env.PATH, HOME: root, PI_CODING_AGENT_DIR: root };
globalThis.fetch = async (url, options) => {
  assert.equal(String(url), origin + "/v1/chat/completions");
  payload = JSON.parse(options.body);
  const chunk = {
    id: "test",
    created: 1,
    model: payload.model,
    object: "chat.completion.chunk",
  };
  const parts = [
    { delta: { role: "assistant", content: "OK" }, finish_reason: null },
    { delta: {}, finish_reason: "stop" },
  ];
  return new Response(
    parts
      .map(
        (part) =>
          `data: ${JSON.stringify({ ...chunk, choices: [{ index: 0, ...part }] })}\n\n`,
      )
      .join("") + "data: [DONE]\n\n",
    { headers: { "content-type": "text/event-stream" } },
  );
};

try {
  const ids = Object.values(JSON.parse(await readFile(catalog, "utf8")));
  const deployment = {
    endpoint: origin,
    host: "pc.test.invalid",
    knownHosts: "/unused",
    ssh: "/nonexistent",
    chatModels: ids,
  };
  const extension = join(root, "pc-image.ts");
  await writeFile(
    extension,
    (await readFile(source, "utf8")).replace(
      "@deployment@",
      JSON.stringify(JSON.stringify(deployment)).slice(1, -1),
    ),
  );
  const fixture = join(root, "mcp.mjs");
  await writeFile(
    fixture,
    `
    import { createInterface } from 'node:readline';
    createInterface({input: process.stdin}).on('line', line => {
      const { id, method, params } = JSON.parse(line);
      if (id === undefined) return;
      const result = method === 'initialize'
        ? { protocolVersion: params.protocolVersion, capabilities: { tools: {} }, serverInfo: { name: 'fixture', version: '1' } }
        : { tools: [{ name: 'lookup', description: 'Test lookup', inputSchema: {type: 'object'} }] };
      process.stdout.write(JSON.stringify({ jsonrpc: '2.0', id, result }) + '\\n');
    });
  `,
  );
  const { createAgentSessionServices, createAgentSessionFromServices } =
    await import(dist + "agent-session-services.js");
  const { SessionManager } = await import(dist + "session-manager.js");
  const { builtInExtensions } = await import(dist + "../extensions/index.js");

  async function open({ mcp, settings = {}, excludeTools } = {}) {
    const agentDir = await mkdtemp(join(root, "agent-"));
    process.env.PI_CODING_AGENT_DIR = agentDir;
    await writeFile(join(agentDir, "settings.json"), JSON.stringify(settings));
    if (mcp)
      await writeFile(
        join(agentDir, "mcp.json"),
        JSON.stringify({
          ...mcp,
          mcpServers: {
            fixture: { command: process.execPath, args: [fixture] },
          },
        }),
      );
    const provider = {
      baseUrl: origin + "/v1",
      api: "openai-completions",
      apiKey: "test-only",
      models: ids.map((id) => ({ id })),
    };
    await writeFile(
      join(agentDir, "models.json"),
      JSON.stringify({ providers: { strata: provider, other: provider } }),
    );
    const services = await createAgentSessionServices({
      cwd: root,
      agentDir,
      resourceLoaderOptions: {
        extensionFactories: builtInExtensions,
        noExtensions: true,
        additionalExtensionPaths: [
          "builtin:codemode",
          "builtin:tool-search",
          "builtin:mcp",
          extension,
        ],
      },
    });
    assert.deepEqual(services.diagnostics, []);
    const runtime = services.modelRuntime;
    const { session } = await createAgentSessionFromServices({
      services,
      model: runtime.getModel("strata", ids[0]),
      excludeTools,
      sessionManager: SessionManager.inMemory(root),
    });
    sessions.push(session);
    const notices = [];
    await session.bindExtensions({
      mode: "tui",
      onError: (error) => notices.push(error.message),
      uiContext: { notify: (message) => notices.push(message) },
    });
    return { session, runtime, notices };
  }

  async function check(
    { session },
    { script, advertised = script, read = true, search = false },
  ) {
    payload = undefined;
    await session.prompt("Hello");
    assert.equal(session.messages.at(-1).stopReason, "stop");
    const names = (payload.tools ?? []).map((tool) => tool.function?.name);
    assert.equal(names.includes("codemode"), script, names.join(", "));
    assert.equal(names.includes("tool_search"), search, names.join(", "));
    assert.equal(names.includes("read"), read, names.join(", "));
    assert.ok(!names.includes("pc_generate_image"));
    assert.equal(
      JSON.stringify(
        payload.messages.filter((m) => m.role === "system"),
      ).includes(hint),
      advertised,
    );
  }

  const bare = await open();
  await check(bare, { script: false });
  assert.ok(bare.runtime.getModelOfType("image", "pc-image", "qwen-image-2.1"));
  const automatic = await open({ mcp: {} });
  await check(automatic, { script: true });
  assert.ok(!automatic.notices.some((message) => message.includes(warning)));
  const optedOut = await open({ mcp: { autoEnableCodemode: false } });
  await check(optedOut, { script: false });
  assert.ok(
    optedOut.notices.some((message) => message.includes(warning)),
    "do not suppress Pi's native diagnostic",
  );
  const alternate = await open({
    mcp: { autoEnableCodemode: false },
    settings: { defaultTools: ["+tool_search"] },
  });
  await check(alternate, { script: false, search: true });
  const excluded = await open({ mcp: {}, excludeTools: ["codemode"] });
  await check(excluded, { script: false });
  const manual = await open({
    settings: { defaultTools: ["+codemode"], codemode: { mode: "only" } },
  });
  await check(manual, { script: true, read: false });
  await manual.session.setModel(manual.runtime.getModel("other", ids[0]));
  await check(manual, { script: true, advertised: false, read: false });
  assert.equal(
    manual.runtime.getModelOfType("image", "pc-image", "qwen-image-2.1"),
    undefined,
  );
  await manual.session.setModel(manual.runtime.getModel("strata", ids[0]));
  await check(manual, { script: true, read: false });
  manual.session.setActiveToolsByName(["read", "bash"]);
  await check(manual, { script: false });
  console.log(
    "Pi native Codemode: bare, MCP auto, opt-out, tool search, CLI exclusion, manual only mode, and model/tool changes passed",
  );
} finally {
  for (const session of sessions) {
    await session.extensionRunner.emit({
      type: "session_shutdown",
      reason: "quit",
    });
    session.dispose();
  }
  globalThis.fetch = fetchBefore;
  process.env = env;
  await rm(root, { recursive: true, force: true });
}
