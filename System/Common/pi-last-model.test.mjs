// Drive the packaged TUI handlers against disposable settings, without a TTY or inference.
import assert from "node:assert/strict";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";

const root = await mkdtemp(join(tmpdir(), "pi-last-model-"));
const dist = join(process.argv[2], "dist");
process.env = {
  PATH: process.env.PATH,
  HOME: root,
  PI_CODING_AGENT_DIR: root,
  PI_OFFLINE: "1",
};
const sessions = [];
try {
  const { createAgentSession } = await import(join(dist, "core/sdk.js"));
  const { SessionManager } = await import(
    join(dist, "core/session-manager.js")
  );
  const { InteractiveMode } = await import(
    join(dist, "modes/interactive/interactive-mode.js")
  );
  const { initTheme } = await import(
    join(dist, "modes/interactive/theme/theme.js")
  );
  initTheme("dark");
  const providers = Object.fromEntries(
    ["first", "second"].map((name) => [
      name,
      {
        baseUrl: "https://fixture.invalid/v1",
        api: "openai-completions",
        apiKey: "fixture",
        models: [{ id: "shared-id", reasoning: true }],
      },
    ]),
  );
  await writeFile(join(root, "models.json"), JSON.stringify({ providers }));
  async function open(sessionManager = SessionManager.inMemory(root), model) {
    const { session } = await createAgentSession({
      cwd: root,
      agentDir: root,
      sessionManager,
      model,
    });
    sessions.push(session);
    return session;
  }
  function tui(session) {
    return {
      session,
      settingsManager: session.settingsManager,
      footer: { invalidate() {} },
      updateEditorBorderColor() {},
      showStatus() {},
      showError: assert.fail,
      maybeWarnAboutAnthropicSubscriptionAuth() {},
      findExactModelMatch: InteractiveMode.prototype.findExactModelMatch,
    };
  }
  const first = await open();
  const handlers = InteractiveMode.prototype;
  await handlers.handleModelCommand.call(tui(first), "second/shared-id");
  handlers.selectThinkingLevel.call(tui(first), "high", false);
  assert.equal(first.model.provider, "second");
  await first.settingsManager.flush();
  const blank = await open();
  assert.equal(blank.model.provider, "second");
  assert.equal(blank.thinkingLevel, "high");
  await handlers.cycleModel.call(tui(blank), "forward");
  await blank.settingsManager.flush();
  assert.equal(blank.model.provider, "first");
  assert.equal((await open()).model.provider, "first");
  const history = SessionManager.inMemory(root);
  history.appendModelChange("second", "shared-id");
  history.appendMessage({ role: "user", content: "fixture", timestamp: 1 });
  const resumed = await open(history);
  assert.equal(resumed.model.provider, "second");
  assert.equal((await open(undefined, first.model)).model.provider, "second");
  assert.equal((await open()).model.provider, "first");
  let picker;
  handlers.showModelSelector.call({
    ...tui(resumed),
    ui: { requestRender() {} },
    updateAvailableProviderCount() {},
    showSelector(create) {
      picker = create(() => {});
    },
  });
  await picker.component.onSelectCallback(resumed.model);
  picker.dispose();
  await resumed.settingsManager.flush();
  assert.equal((await open()).model.provider, "second");
  console.log(
    "Pi last selection: empty sessions, provider, cycling, thinking, resume and explicit override passed",
  );
} finally {
  for (const session of sessions) session.dispose();
  await rm(root, { recursive: true, force: true });
}
