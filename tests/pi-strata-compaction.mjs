import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const [, , pi, overridesFile] = process.argv;
const core = pathToFileURL(join(pi, "dist/core/")).href;
const { SettingsManager } = await import(core + "settings-manager.js");
const { shouldCompact } = await import(core + "compaction/compaction.js");
const modelOverrides = JSON.parse(readFileSync(overridesFile, "utf8"));
const settings = SettingsManager.inMemory({ compaction: { modelOverrides } });
const contextWindow = 219000;
// Representative estimate between the generic and managed thresholds.
const handoffEstimate = 200000;

const managed = [
  "qwen4-titan",
  "unsloth/Qwen4",
  "unsloth/Qwen4-35B-A3B",
  "AtomicChat/Muse-Glimmer-1.5-30B",
];
assert.deepEqual(
  Object.keys(modelOverrides).sort(),
  managed.map((id) => `strata/${id}`).sort(),
);
for (const id of managed) {
  const compaction = settings.getCompactionSettings({ provider: "strata", id });
  assert.equal(compaction.reserveTokens, 32768, id);
  assert.equal(compaction.keepRecentTokens, 12288, id);
  assert.equal(shouldCompact(186232, contextWindow, compaction), false, id);
  assert.equal(
    shouldCompact(handoffEstimate, contextWindow, compaction),
    true,
    id,
  );
}
const unrelated = settings.getCompactionSettings({
  provider: "openai",
  id: "qwen4-titan",
});
assert.deepEqual(unrelated, SettingsManager.inMemory().getCompactionSettings());
assert.equal(shouldCompact(handoffEstimate, contextWindow, unrelated), false);
console.log(
  "Pi /llm: current and legacy model IDs compact before the near-limit handoff; other providers unchanged",
);
