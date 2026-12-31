// Run the packaged extension through Pi's own loader, with no network or user state.
import assert from "node:assert/strict";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { createRequire, syncBuiltinESMExports } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";
import timers from "node:timers/promises";

const [pi, extension] = process.argv.slice(2);
const home = await mkdtemp(join(tmpdir(), "pi-web-search-"));
process.env = { PATH: process.env.PATH, HOME: home, PI_CODING_AGENT_DIR: home };
const require = createRequire(join(pi, "package.json"));
const {
  Dispatcher,
  getGlobalDispatcher,
  setGlobalDispatcher,
} = require("undici");
const dispatcher = new Dispatcher();
dispatcher.dispatch = (options) => options;
setGlobalDispatcher(dispatcher);

const waits = [];
const sleep = timers.setTimeout;
timers.setTimeout = (ms, value, options) => {
  if (!options?.signal) return sleep(ms, value, options);
  waits.push(ms);
  return sleep(0, value, options);
};
syncBuiltinESMExports();

const requests = [];
let replies = [];
const mockFetch = async (url, init) => {
  const options = (init.dispatcher ?? getGlobalDispatcher()).dispatch({}, {});
  requests.push({ url, body: init.body, options });
  return replies.shift()(init.signal);
};
globalThis.fetch = mockFetch;
const data = (event) => `data: ${JSON.stringify(event)}\n\n`;
const delta = (text) =>
  data({ type: "response.output_text.delta", delta: text });
const success = () =>
  new Response(delta("complete") + data({ type: "response.completed" }));
const broken = () =>
  new Response(
    new ReadableStream({
      pull(controller) {
        const cause = Object.assign(new Error("secret socket info"), {
          code: "UND_ERR_BODY_TIMEOUT",
        });
        controller.error(new TypeError("terminated", { cause }));
      },
    }),
  );
const http = (status, headers) => () =>
  new Response("secret response body", { status, headers });

try {
  const { loadExtensions } = await import(
    join(pi, "dist/core/extensions/loader.js")
  );
  const { errors, extensions, runtime } = await loadExtensions(
    [join(extension, "index.ts")],
    home,
  );
  assert.deepEqual(errors, []);
  runtime.getThinkingLevel = () => "low";
  const tool = extensions[0].tools.get("web_search").definition;
  const contextTool = extensions[0].tools.get("url_context").definition;
  const astra = {
    provider: "openai-codex",
    api: "openai-codex-responses",
    id: "gpt-6.3-astra",
    baseUrl: "https://fixture.invalid",
  };
  const modelRegistry = {
    find: (provider, id) =>
      provider === astra.provider && id === astra.id ? astra : undefined,
    getApiKeyAndHeaders: async () => ({
      ok: true,
      apiKey: "fake",
      headers: { "chatgpt-account-id": "test" },
    }),
  };
  const params = { query: "public test query", urls: ["https://example.org/"] };
  async function run(
    sequence,
    model = astra,
    controller = new AbortController(),
    onRetry,
  ) {
    requests.length = waits.length = 0;
    replies = sequence;
    const updates = [];
    const result = await tool.execute(
      "search",
      params,
      controller.signal,
      (update) => {
        if (update.details.retry) {
          updates.push(update.content[0].text);
          onRetry?.();
        }
      },
      { model, modelRegistry },
    );
    assert.equal(replies.length, 0);
    for (const { options } of requests) {
      assert.deepEqual(options, {
        headersTimeout: 900000,
        bodyTimeout: 900000,
      });
    }
    assert.doesNotMatch(JSON.stringify([updates, result]), /secret/);
    return { result, updates };
  }

  const { muse } = JSON.parse(
    await readFile(join(extension, "pi-pc-models.json"), "utf8"),
  );
  const pc = {
    id: muse,
    api: "openai-completions",
    provider: "strata",
    baseUrl: "https://pc.tail5e192.ts.net/v1",
  };
  const { result, updates } = await run(
    [
      broken,
      () => new Response(delta("discard")),
      http(503, { "Retry-After": "6" }),
      success,
    ],
    pc,
  );
  assert.equal(result.content[0].text, "complete");
  assert.equal(result.details.model, astra.id);
  assert.deepEqual(waits, [1000, 2000, 6000]);
  assert.match(updates[0], /UND_ERR_BODY_TIMEOUT.*Retry 1\/3/);
  assert.match(updates[1], /ERR_STREAM_PREMATURE_CLOSE/);
  assert.match(updates[2], /HTTP 503.*Retry 3\/3/);
  assert.equal(requests.length, 4);
  for (const request of requests) {
    assert.equal(request.url, "https://fixture.invalid/codex/responses");
    assert.equal(request.body, requests[0].body);
    const body = JSON.parse(request.body);
    assert.equal(body.model, astra.id);
    assert.deepEqual(body.input, [
      {
        role: "user",
        content: [
          {
            type: "input_text",
            text: `${params.query}\n\nAlso analyze these URLs:\n${params.urls[0]}`,
          },
        ],
      },
    ]);
  }

  // web_search serializes its own Codex body, bypassing Pi's chat serializer.
  const codex = {
    ...astra,
    baseUrl: "https://chatgpt.com/backend-api",
    reasoning: true,
    thinkingLevelMap: { minimal: "low", xhigh: "xhigh", max: "max" },
  };
  for (const provider of [
    astra.provider,
    ...[2, 3, 4].map((slot) => `openai-codex-account-${slot}`),
  ]) {
    for (const [level, effort] of [
      ["persistent", "disabled"],
      ["ultra", "xhigh"],
      ["max", "max"],
      ["minimal", "low"],
    ]) {
      runtime.getThinkingLevel = () => level;
      const { result } = await run([success], { ...codex, provider });
      assert.equal(result.content[0].text, "complete");
      assert.equal(JSON.parse(requests[0].body).reasoning.effort, effort);
    }
  }
  runtime.getThinkingLevel = () => "persistent";
  await run([success], { ...codex, id: "other" });
  assert.equal(JSON.parse(requests[0].body).reasoning.effort, "max");
  runtime.getThinkingLevel = () => "low";

  const exhausted = await run(Array(4).fill(broken));
  assert.equal(requests.length, 4);
  assert.deepEqual(waits, [1000, 2000, 4000]);
  assert.equal(exhausted.result.isError, true);
  assert.equal(exhausted.result.details.error, true);
  assert.match(
    exhausted.result.content[0].text,
    /UND_ERR_BODY_TIMEOUT.*15 min.*4 attempts/,
  );
  for (const status of [400, 401, 403, 429]) {
    const { result } = await run([http(status)]);
    assert.equal(result.isError, true);
    assert.match(result.content[0].text, new RegExp(`HTTP ${status}`));
    assert.deepEqual(waits, []);
    assert.equal(requests.length, 1);
  }
  const connect = await run([
    () => {
      throw new TypeError("fetch failed", { cause: { code: "ECONNRESET" } });
    },
    success,
  ]);
  assert.match(connect.updates[0], /ECONNRESET/);
  assert.equal(connect.result.content[0].text, "complete");
  for (const reply of [
    http(503, { "Retry-After": "90" }),
    () => new Response(data({ type: "response.incomplete" })),
    () => new Response(data({ type: "response.failed", message: "denied" })),
  ]) {
    const { result } = await run([reply]);
    assert.equal(result.isError, true);
    assert.deepEqual(waits, []);
    assert.equal(requests.length, 1);
  }
  const cancelled = new AbortController();
  const stopped = await run([broken], astra, cancelled, () =>
    cancelled.abort(),
  );
  assert.match(stopped.result.content[0].text, /cancelled/);
  assert.equal(requests.length, 1);
  await run([], astra, cancelled);
  assert.equal(requests.length, 0);
  const active = new AbortController();
  await run(
    [
      () => {
        active.abort();
        return broken();
      },
    ],
    astra,
    active,
  );
  assert.equal(requests.length, 1);
  assert.deepEqual(waits, []);

  // The Google provider is shared with url_context. It must use the ordinary
  // dispatcher there even if another web_search uses the same provider.
  const google = {
    provider: "google",
    api: "google-generative-ai",
    id: "fixture",
    baseUrl: astra.baseUrl,
  };
  await run([http(401)], google);
  replies = [http(503)];
  await contextTool.execute(
    "context",
    params,
    new AbortController().signal,
    undefined,
    { model: google, modelRegistry },
  );
  assert.equal(requests.length, 2);
  assert.deepEqual(requests[1].options, {});
  assert.strictEqual(globalThis.fetch, mockFetch);
  assert.strictEqual(getGlobalDispatcher(), dispatcher);
  console.log(
    "Pi web_search: timeout scope, retries, stream integrity, route, errors and cancellation passed",
  );
} finally {
  await rm(home, { recursive: true, force: true });
}
