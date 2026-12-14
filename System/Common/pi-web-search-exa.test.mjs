import test from 'node:test';
import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';
const { searchRoute, exaSearch } = await import(process.argv[2] ? pathToFileURL(process.argv[2]) : './pi-web-search-exa.ts');
const signal = new AbortController().signal;

test('one route selected by the current model capability', () => {
  for (const kind of ['openai', 'google', 'anthropic', 'deepseek', 'xai', 'ollama']) assert.equal(searchRoute(kind), 'native');
  assert.equal(searchRoute('unsupported'), 'exa');
  assert.equal(searchRoute(undefined), 'none');
});

test('SSE tool call sends only the query, no URLs, secrets or session history', async () => {
  const search = await exaSearch({ query: 'Nix official documentation' }, signal, async (url, request) => {
    assert.equal(url, 'https://mcp.exa.ai/mcp?tools=web_search_exa');
    assert.equal(request.redirect, 'error');
    assert.equal(request.headers.Authorization, undefined);
    const { id, method, params } = JSON.parse(request.body);
    assert.equal(id, 1);
    assert.equal(method, 'tools/call');
    assert.equal(params.name, 'web_search_exa');
    assert.equal(params.arguments.query, 'Nix official documentation');
    const reply = { id, result: { content: [{ type: 'text', text: 'Nix: https://nixos.org/' }] } };
    return new Response(`event: message\r\ndata: ${JSON.stringify(reply)}\r\n\r\n`, { headers: { 'Content-Type': 'text/event-stream' } });
  });
  assert.match(search.content[0].text, /https:\/\/nixos.org\//);
  assert.deepEqual(search.details, { route: 'exa' });
});

test('reject URL overrides before network and fail closed on quota or result errors', async () => {
  const blocked = await exaSearch({ query: 'read', urls: ['http://localhost/secret'] }, signal, () => assert.fail('unexpected request'));
  assert.match(blocked.details.error, /query only/);
  const limited = await exaSearch({ query: 'example' }, signal, async () => new Response(null, { status: 429 }));
  assert.match(limited.details.error, /429/);
  const empty = await exaSearch({ query: 'example' }, signal, async () => Response.json({ id: 1, result: { content: [] } }));
  assert.match(empty.details.error, /no search results/);
});

test('bounds remote output', async () => {
  const content = text => async () => Response.json({ id: 1, result: { content: [{ type: 'text', text }] } });
  const truncated = await exaSearch({ query: 'example' }, signal, content('x'.repeat(32_000)));
  assert.match(truncated.content[0].text, /Results truncated/);
  assert.ok(truncated.content[0].text.length < 17_000);
  const oversized = await exaSearch({ query: 'example' }, signal, content('x'.repeat(600_000)));
  assert.ok(oversized.details.error);
});
