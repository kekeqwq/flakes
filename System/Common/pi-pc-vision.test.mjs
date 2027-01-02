import assert from "node:assert/strict";
import test from "node:test";
import { mkdir, mkdtemp, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import models from "./pi-pc-models.json" with { type: "json" };
import legacy from "./pi-pc-legacy.json" with { type: "json" };
import { pcSearchModel, usesPcSearch } from "./pi-pc-search.ts";
import install, {
  isPcModel,
  inspectImage,
  clipboardPaths,
  clipboardImage,
} from "./pi-pc-vision.ts";

const uuid = "23b43513-e94f-4f14-8d20-d3468c1e27e2";
const upload = (home) =>
  join(
    home,
    "Library/Application Support/rex/uploads",
    "1377-99c90c721c06ed90",
    uuid,
    uuid,
    `rex-clipboard-${uuid}.png`,
  );

test("Rex uploads accept literal and shell-escaped spaces for this user only", () => {
  const home = "/Users/test.user";
  const path = upload(home);
  assert.deepEqual(
    clipboardPaths(`${path.replaceAll(" ", "\\ ")} 读图\n${path}`, home),
    [path],
  );
  for (const bad of [
    upload("/Users/other"),
    `https://example.com${path}`,
    `${path}.bak`,
    path.replace("/uploads/", "/uploads/../uploads/"),
  ])
    assert.deepEqual(clipboardPaths(bad, home), [], bad);
  const tmp = "/var/folders/ab/cd/T/rex-clipboard-a1.png";
  assert.deepEqual(clipboardPaths(`${tmp} 看一下`, home), [tmp]);
});

test("Rex uploads enforce the real directory, file type and no symlinks", async () => {
  const home = await mkdtemp(join(tmpdir(), "pc-vision-"));
  const path = upload(home);
  const data = Buffer.from("89504e470d0a1a0a", "hex");
  try {
    await mkdir(dirname(path), { recursive: true });
    await writeFile(path, data);
    assert.deepEqual(await clipboardImage(path, home), {
      type: "image",
      mimeType: "image/png",
      data: data.toString("base64"),
    });
    await writeFile(path, "not an image");
    await assert.rejects(clipboardImage(path, home), /invalid image header/);
    await rm(path);
    const outside = join(home, "outside");
    await mkdir(outside);
    const target = join(outside, `rex-clipboard-${uuid}.png`);
    await writeFile(target, data);
    await symlink(target, path);
    await assert.rejects(clipboardImage(path, home), { code: "ELOOP" });
    await rm(dirname(path), { recursive: true });
    await symlink(outside, dirname(path));
    await assert.rejects(
      clipboardImage(path, home),
      /outside clipboard directory/,
    );
  } finally {
    await rm(home, { recursive: true, force: true });
  }
});

const baseUrl = "https://pc.tail5e192.ts.net/v1";
const img = (data) => ({ type: "image", mimeType: "image/png", data });

test("Astra search only follows managed local chat models", () => {
  assert.deepEqual(pcSearchModel, {
    provider: "openai-codex",
    id: "gpt-6.3-astra",
  });
  const pc = {
    provider: "strata",
    api: "openai-completions",
    baseUrl,
    id: models.muse,
  };
  for (const id of [...Object.values(models), ...legacy]) {
    assert.ok(usesPcSearch({ ...pc, id }), id);
  }
  for (const change of [
    { provider: "openai" },
    { api: "llama-cpp-classify" },
    { id: "future-model" },
    { id: "AtomicChat/NemoChonk-Nano-95B-A7B" },
    { id: "unsloth/NemoChonk-Nano-95B-A7B" },
    { id: "AtomicChat/Qwen4-35B-A3B" },
    { id: "HauhauCS/Muse-Glimmer-1.5-30B-Uncensored-HauhauCS-Aggressive" },
    { id: "nokeepai/Muse-Glimmer-1.5-30B-Unbound" },
    { id: "AtomicChat-Qwen4" },
    { id: "qwen4-atomic" },
    { baseUrl: baseUrl + "?x" },
    { baseUrl: "https://pc.tail5e192.ts.net.example.org/v1" },
    { baseUrl: "https://pc.tail5e192.ts.net:8443/v1" },
  ]) {
    assert.equal(usesPcSearch({ ...pc, ...change }), false);
  }
});

test("exact PC origin, no model ID allowlist", () => {
  for (const id of [...Object.values(models), ...legacy, "future-model"]) {
    assert.ok(isPcModel({ id, baseUrl }));
  }
  for (const url of [
    "http://pc.tail5e192.ts.net",
    baseUrl + "?x",
    "https://pc.tail5e192.ts.net.evil.test/v1",
    "https://user@pc.tail5e192.ts.net/v1",
    "https://pc.tail5e192.ts.net:8443/v1",
    "https://pc.tail5e192.ts.net/elsewhere",
  ]) {
    assert.ok(!isPcModel({ baseUrl: url }), url);
  }
});

test("short call has one image and one question, no tools or redirects", async () => {
  const out = await inspectImage(
    models.titan,
    img("AAAA"),
    "read the battery",
    undefined,
    async (url, options) => {
      assert.equal(url, `${baseUrl}/chat/completions`);
      assert.equal(options.redirect, "error");
      const b = JSON.parse(options.body);
      assert.equal(b.model, models.titan);
      assert.equal(b.messages.length, 1);
      assert.equal(
        b.messages[0].content[0].image_url.url,
        "data:image/png;base64,AAAA",
      );
      assert.match(b.messages[0].content[1].text, /read the battery/);
      assert.equal(b.tools, undefined);
      return Response.json({ choices: [{ message: { content: "80%" } }] });
    },
  );
  assert.match(out, /80%/);
  await assert.rejects(
    inspectImage(
      "other",
      img("AAAA"),
      "",
      undefined,
      async () => new Response("busy", { status: 429 }),
    ),
    /429/,
  );
});

test("visible read confirmation only after a fresh successful inspection", async () => {
  let handler;
  install({ on: (_, fn) => (handler = fn) });
  const notices = [];
  const ctx = {
    model: { id: "future-model", baseUrl, input: ["text", "image"] },
    hasUI: true,
    ui: { notify: (...args) => notices.push(args) },
  };
  const project = (content, timestamp = 1) =>
    handler({ messages: [{ role: "user", timestamp, content }] }, ctx);
  const previousFetch = globalThis.fetch;
  let calls = 0;
  globalThis.fetch = async () => {
    if (++calls === 1) return new Response("busy", { status: 429 });
    return Response.json({
      choices: [{ message: { content: "private text" } }],
    });
  };
  try {
    const attachment = [img("AAAA")];
    await project(attachment);
    await project(attachment);
    await project(attachment);
    await project("/var/folders/ab/cd/T/rex-clipboard-01234.png", 2);
    ctx.signal = AbortSignal.abort();
    await project(attachment, 3);
    assert.equal(calls, 2);
    assert.deepEqual(
      notices.map(([, level]) => level),
      ["warning", "info", "warning"],
    );
    assert.match(notices[1][0], /future-model 已读图/);
    assert.match(notices[2][0], /重新附图/);
    assert.doesNotMatch(
      JSON.stringify(notices),
      /private text|clipboard-|AAAA/,
    );
  } finally {
    globalThis.fetch = previousFetch;
  }
});

test("older read results don't use the latest tool batch's quota", async () => {
  let handler;
  install({
    on(_name, fn) {
      handler = fn;
    },
  });
  const assistant = { role: "assistant", content: [] };
  const result = (id) => ({
    role: "toolResult",
    toolCallId: id,
    content: [img(id)],
  });
  const user = {
    role: "user",
    timestamp: 1,
    content: "Inspect these screenshots",
  };
  const model = { id: models.muse, baseUrl, input: ["text", "image"] };
  const previousFetch = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (_url, opts) => {
    const id = JSON.parse(opts.body).messages[0].content[0].image_url.url.split(
      ",",
    )[1];
    calls.push(id);
    return Response.json({
      choices: [{ message: { content: `observed ${id}` } }],
    });
  };
  try {
    const first = [
      user,
      assistant,
      ...["AAAA", "BBBB", "CCCC", "DDDD"].map(result),
    ];
    const limited = await handler({ messages: first }, { model });
    assert.match(limited.messages.at(-1).content[0].text, /at most three/);
    const next = await handler(
      { messages: [...first, assistant, result("EEEE")] },
      { model },
    );
    assert.match(next.messages.at(-1).content[0].text, /observed EEEE/);
    assert.match(next.messages[2].content[0].text, /observed AAAA/);
    assert.deepEqual(calls, ["AAAA", "BBBB", "CCCC", "EEEE"]);
    const newTurn = await handler(
      {
        messages: [
          ...first,
          { ...user, timestamp: 2 },
          assistant,
          result("FFFF"),
        ],
      },
      { model },
    );
    assert.match(newTurn.messages.at(-1).content[0].text, /observed FFFF/);
  } finally {
    globalThis.fetch = previousFetch;
  }
});

test("request projection is non-destructive, strips old images, and caches active observations", async () => {
  let handler;
  install({
    on(name, fn) {
      assert.equal(name, "context_with_system");
      handler = fn;
    },
  });
  const messages = [
    { role: "system", content: "keep me" },
    { role: "user", timestamp: 1, content: [img("AAAA")] },
    { role: "assistant", content: [{ type: "text", text: "history" }] },
    {
      role: "user",
      timestamp: 2,
      content: [{ type: "text", text: "in the new screenshot" }, img("BBBB")],
    },
    { role: "toolResult", toolCallId: "read1", content: [img("CCCC")] },
  ];
  const previousFetch = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (_url, opts) => {
    const b = JSON.parse(opts.body);
    calls.push(b);
    return Response.json({
      choices: [
        {
          message: {
            content: `observed ${b.messages[0].content[0].image_url.url.slice(-4)}`,
          },
        },
      ],
    });
  };
  try {
    const model = { id: "future", baseUrl, input: ["text", "image"] };
    assert.equal(
      await handler(
        { messages },
        { model: { ...model, baseUrl: "https://other.test/v1" } },
      ),
      undefined,
    );
    const one = await handler({ messages }, { model });
    const two = await handler({ messages }, { model });
    assert.equal(calls.length, 2);
    assert.deepEqual(one, two);
    assert.equal(one.messages[0], messages[0]);
    assert.match(one.messages[1].content[0].text, /omitted/);
    assert.match(one.messages[3].content[1].text, /observed BBBB/);
    assert.match(one.messages[4].content[0].text, /observed CCCC/);
    assert.equal(messages[3].content[1].type, "image");
    assert.equal(
      await handler(
        { messages: [{ role: "user", content: "text", timestamp: 3 }] },
        { model },
      ),
      undefined,
    );
  } finally {
    globalThis.fetch = previousFetch;
  }
});
