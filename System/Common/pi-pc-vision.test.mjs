import assert from "node:assert/strict";
import test from "node:test";
import install, { isPcModel, inspectImage } from "./pi-pc-vision.ts";

const baseUrl = "https://pc.tail5e192.ts.net/v1";
const img = data => ({ type: "image", mimeType: "image/png", data });

test("exact PC origin, no model ID allowlist", () => {
  for (const id of ["qwen4-titan", "qwen4-atomic", "future-model"]) {
    assert.ok(isPcModel({ id, baseUrl }));
  }
  for (const url of ["http://pc.tail5e192.ts.net", baseUrl + "?x", "https://pc.tail5e192.ts.net.evil.test/v1",
    "https://user@pc.tail5e192.ts.net/v1", "https://pc.tail5e192.ts.net:8443/v1", "https://pc.tail5e192.ts.net/elsewhere"]) {
    assert.ok(!isPcModel({ baseUrl: url }), url);
  }
});

test("short call has one image and one question, no tools or redirects", async () => {
  const out = await inspectImage("qwen4-atomic", img("AAAA"), "read the battery", undefined, async (url, options) => {
    assert.equal(url, `${baseUrl}/chat/completions`);
    assert.equal(options.redirect, "error");
    const b = JSON.parse(options.body);
    assert.equal(b.model, "qwen4-atomic");
    assert.equal(b.messages.length, 1);
    assert.equal(b.messages[0].content[0].image_url.url, "data:image/png;base64,AAAA");
    assert.match(b.messages[0].content[1].text, /read the battery/);
    assert.equal(b.tools, undefined);
    return Response.json({ choices: [{ message: { content: "80%" } }] });
  });
  assert.match(out, /80%/);
  await assert.rejects(inspectImage("other", img("AAAA"), "", undefined, async () => new Response("busy", { status: 429 })), /429/);
});

test("request projection is non-destructive, strips old images, and caches active observations", async () => {
  let handler;
  install({ on(name, fn) { assert.equal(name, "context_with_system"); handler = fn; } });
  const messages = [
    { role: "system", content: "keep me" },
    { role: "user", timestamp: 1, content: [img("AAAA")] },
    { role: "assistant", content: [{ type: "text", text: "history" }] },
    { role: "user", timestamp: 2, content: [{ type: "text", text: "in the new screenshot" }, img("BBBB")] },
    { role: "toolResult", toolCallId: "read1", content: [img("CCCC")] },
  ];
  const previousFetch = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (_url, opts) => {
    const b = JSON.parse(opts.body);
    calls.push(b);
    return Response.json({ choices: [{ message: { content: `observed ${b.messages[0].content[0].image_url.url.slice(-4)}` } }] });
  };
  try {
    const model = { id: "future", baseUrl, input: ["text", "image"] };
    assert.equal(await handler({ messages }, { model: { ...model, baseUrl: "https://other.test/v1" } }), undefined);
    const one = await handler({ messages }, { model });
    const two = await handler({ messages }, { model });
    assert.equal(calls.length, 2);
    assert.deepEqual(one, two);
    assert.equal(one.messages[0], messages[0]);
    assert.match(one.messages[1].content[0].text, /omitted/);
    assert.match(one.messages[3].content[1].text, /observed BBBB/);
    assert.match(one.messages[4].content[0].text, /observed CCCC/);
    assert.equal(messages[3].content[1].type, "image");
    assert.equal(await handler({ messages: [{ role: "user", content: "text", timestamp: 3 }] }, { model }), undefined);
  } finally {
    globalThis.fetch = previousFetch;
  }
});
