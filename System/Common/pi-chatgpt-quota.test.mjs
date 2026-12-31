import assert from "node:assert/strict";
import { test } from "node:test";
import { registerHooks } from "node:module";

// The installed Pi supplies pi-tui; use plain single-column text in these fixtures.
const hooks = registerHooks({
  resolve(specifier, context, next) {
    if (specifier !== "@earendil-works/pi-tui") return next(specifier, context);
    return {
      shortCircuit: true,
      url:
        "data:text/javascript," +
        encodeURIComponent(`
      export const visibleWidth = (text) => text.length;
      export const truncateToWidth = (text, width) => text.slice(0, width);
    `),
    };
  },
});
const { default: quotaExtension, parseQuota } =
  await import("./pi-chatgpt-quota.ts");
const { default: footerExtension } = await import("./pi-compact-footer.ts");
hooks.deregister();

const codex = [
  "openai-codex",
  ...[2, 3, 4].map((n) => `openai-codex-account-${n}`),
];
const direct = "openai";
const token = (id) =>
  `mock.${Buffer.from(JSON.stringify({ "https://api.openai.com/auth": { chatgpt_account_id: id } })).toString("base64url")}.mock`;
const window = (used_percent, limit_window_seconds, reset_at) => ({
  used_percent,
  limit_window_seconds,
  reset_at,
});

test("use the reported window duration and reset; don't invent absent windows", () => {
  assert.deepEqual(
    parseQuota({
      rate_limit: {
        primary_window: window(83, 604800, 1800000000),
        secondary_window: null,
      },
    }),
    {
      windows: [
        { id: "primary", label: "7d", remaining: 17, reset: 1800000000000 },
      ],
      blocked: false,
    },
  );
  assert.equal(
    parseQuota({ rate_limit: { primary_window: window("0", 18000) } }),
    undefined,
  );
  assert.deepEqual(parseQuota({ rate_limit: { limit_reached: true } }), {
    windows: [],
    blocked: true,
  });
});

function harness() {
  const events = {},
    commands = {},
    notices = [];
  const models = [...codex, direct].map((provider) => ({
    provider,
    id: "gpt-6.2-sol",
    reasoning: true,
  }));
  let footer;
  const statuses = new Map();
  const signedIn = new Set(models.map(({ provider }) => provider));
  const ctx = {
    mode: "tui",
    hasUI: true,
    cwd: "/example",
    model: models[0],
    getContextUsage: () => ({ contextWindow: 272000, percent: 23.6 }),
    ui: {
      notify: (...args) => notices.push(args),
      setStatus: (key, text) =>
        text === undefined ? statuses.delete(key) : statuses.set(key, text),
      setFooter(factory) {
        footer?.dispose();
        footer = factory?.(
          { requestRender() {} },
          { fg: (_, text) => text },
          {
            getGitBranch: () => "master",
            onBranchChange: () => () => {},
            getExtensionStatuses: () => statuses,
          },
        );
      },
    },
    modelRegistry: {
      getAll: () => models,
      isUsingOAuth: ({ provider }) => signedIn.has(provider),
      getProviderAuth: async (provider) => ({
        source: "OAuth",
        auth: { apiKey: token(provider) },
      }),
    },
  };
  const pi = {
    on(name, fn) {
      const previous = events[name];
      events[name] = (...args) => {
        previous?.(...args);
        fn(...args);
      };
    },
    registerCommand: (name, cmd) => {
      commands[name] = cmd;
    },
    getSessionName: () => undefined,
    getThinkingLevel: () => "medium",
  };
  footerExtension(pi);
  quotaExtension(pi);
  return {
    ctx,
    models,
    signedIn,
    events,
    commands,
    notices,
    render: (width) => footer?.render(width),
  };
}

test("/quota checks four distinct Codex slots, warns once, and never sends direct OAuth", async (t) => {
  const h = harness();
  const requests = [];
  t.mock.method(globalThis, "fetch", async (url, options) => {
    assert.equal(url, "https://chatgpt.com/backend-api/wham/usage");
    assert.equal(options.redirect, "error");
    const provider = options.headers["ChatGPT-Account-Id"];
    assert.equal(options.headers.Authorization, `Bearer ${token(provider)}`);
    requests.push(provider);
    if (provider === codex[3]) return new Response("not JSON", { status: 503 });
    return Response.json({
      rate_limit: {
        primary_window: window(provider === codex[1] ? 80 : 23, 18000),
      },
    });
  });
  h.events.session_start({}, h.ctx);
  await h.commands.quota.handler("", h.ctx);
  assert.deepEqual(requests.sort(), [...codex].sort());
  const summary = h.notices.find(([text]) => text.includes("Codex #1"))[0];
  assert.match(summary, /Codex #2: 5h 20% left/);
  assert.match(summary, /Codex #4: usage unavailable \(HTTP 503\)/);
  assert.doesNotMatch(summary, /ChatGPT \(openai\)/);
  const footer = h.render(100);
  assert.equal(footer.length, 2);
  assert.equal(footer[0], "/example (master)");
  assert.match(
    footer[1],
    /^5h 77% · 7d — · 23\.6%\/272k +\(openai-codex\) gpt-6\.2-sol • medium$/,
  );
  assert.equal(h.render(28)[1], "5h 77% · 7d — · 23.6%/272k");
  h.ctx.model = h.models.at(-1);
  h.events.model_select({ model: h.ctx.model }, h.ctx);
  assert.match(
    h.render(100)[1],
    /^23\.6%\/272k +\(openai\) gpt-6\.2-sol • medium$/,
  );
  h.ctx.model = { provider: "strata", id: "muse" };
  h.events.model_select({ model: h.ctx.model }, h.ctx);
  assert.match(h.render(100)[1], /^23\.6%\/272k +\(strata\) muse$/);
  h.ctx.ui.setStatus("demo", "extension status");
  assert.equal(h.render(100)[2], "extension status");
  await h.commands.quota.handler("", h.ctx);
  assert.equal(h.notices.filter(([, level]) => level === "warning").length, 1);
  h.signedIn.delete(codex[1]);
  requests.length = 0;
  h.notices.length = 0;
  await h.commands.quota.handler("", h.ctx);
  assert.ok(!requests.includes(codex[1]));
  assert.match(h.notices.at(-1)[0], /Codex #2: not signed in with ChatGPT/);
});

test("starting on original OpenAI shows only model/context and doesn't query quota", (t) => {
  const h = harness();
  const fetch = t.mock.method(globalThis, "fetch", () => {
    throw new Error("unexpected query");
  });
  h.ctx.model = h.models.at(-1);
  h.events.session_start({}, h.ctx);
  assert.equal(h.render(100).length, 2);
  assert.match(
    h.render(100)[1],
    /^23\.6%\/272k +\(openai\) gpt-6\.2-sol • medium$/,
  );
  assert.equal(h.notices.length, 0);
  assert.equal(fetch.mock.callCount(), 0);
});
