import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import { join } from "node:path";

const { default: register } = await import(
  pathToFileURL(join(process.argv[2], "dist/extensions/llama/index.js"))
);
let command;
register({
  on() {},
  registerProvider() {},
  registerCommand(name, options) {
    assert.equal(name, "llama");
    command = options;
  },
});
assert.equal(command.getArgumentCompletions("st")[0].value, "stop");

const models = new Map([
  ["live", "loaded"],
  ["sleep", "sleeping"],
  ["load", "loading"],
  ["idle", "unloaded"],
  ["download", "downloading"],
]);
const unloaded = [];
let fail;
let requests = 0;
const origin = "http://127.0.0.1:9931";
const originalFetch = globalThis.fetch;
globalThis.fetch = async (url, init) => {
  requests++;
  if (url === `${origin}/models/unload` && init.method === "POST") {
    const { model } = JSON.parse(init.body);
    unloaded.push(model);
    if (model === fail) return Response.json({}, { status: 409 });
    models.set(model, "unloaded");
    return Response.json({});
  }
  if (url === `${origin}/models`) {
    return Response.json({
      data: [...models].map(([id, value]) => ({ id, status: { value } })),
    });
  }
  throw new Error(`Unexpected request: ${url}`);
};
const messages = [];
let idle = true;
const ctx = {
  mode: "tui",
  isIdle: () => idle,
  ui: { notify: (text, level) => messages.push({ text, level }) },
  modelRegistry: {
    async getProviderAuth() {
      return { auth: { baseUrl: origin } };
    },
    async refresh() {
      return { errors: new Map() };
    },
  },
};
try {
  idle = false;
  await command.handler("stop", ctx);
  assert.equal(requests, 0);
  assert.match(messages.at(-1).text, /current Pi turn/);
  idle = true;
  await command.handler("bad", ctx);
  assert.equal(requests, 0);
  assert.match(messages.at(-1).text, /Usage:/);
  await command.handler("stop", ctx);
  assert.deepEqual(unloaded, ["live", "sleep", "load"]);
  assert.match(messages.at(-1).text, /All llama.cpp models unloaded/);
  await command.handler("stop", ctx);
  assert.equal(unloaded.length, 3);
  assert.match(messages.at(-1).text, /No llama.cpp models are loaded/);
  models.set("live", "loaded");
  models.set("sleep", "sleeping");
  fail = "live";
  await command.handler("stop", ctx);
  assert.deepEqual(unloaded.slice(-2), ["live", "sleep"]);
  assert.equal(models.get("sleep"), "unloaded");
  assert.equal(messages.at(-1).level, "warning");
  assert.match(messages.at(-1).text, /not confirmed for: live/);
} finally {
  globalThis.fetch = originalFetch;
}
console.log(
  "Pi /llama stop: unloads workers, keeps downloads, reports partial failure",
);
