// Build-time adjustments for the pinned pi-provider-workbuddy sources. Fail on drift.
import assert from "node:assert/strict";
import { readFileSync, unlinkSync, writeFileSync } from "node:fs";

function patch(file, edits) {
  let source = readFileSync(file, "utf8");
  for (const [pattern, replacement = ""] of edits) {
    const next = source.replace(pattern, replacement);
    assert.notEqual(next, source, `${file}: missing ${pattern}`);
    source = next;
  }
  writeFileSync(file, source);
}

// Keep the plugin's own OAuth storage, never search other applications for accounts.
unlinkSync("at-rest.ts");
patch("auth.ts", [
  [/^[\s\S]*?(?=import \{ createHash)/],
  [
    /\/\*\* Basename of the live[\s\S]*?(?=export const WORKBUDDY_PLUGIN_AUTH_ENV)/,
  ],
  [/\/\*\* Platform-default directories[\s\S]*?(?=export function expiryToMs)/],
  [
    /\/\*\*\n \* Every credential file[\s\S]*?(?=export interface ReadCredentialResult)/,
  ],
  [
    /\/\*\*\n \* Read the best available[\s\S]*?(?=export function pluginDataDir)/,
  ],
  [/\{ recursive: true \}/g, "{ recursive: true, mode: 0o700 }"],
  [/(writeFileSync\(.+), 'utf8'\)/g, "$1, { mode: 0o600 })"],
]);
patch("store.ts", [
  ["  readDesktopCredential,\n"],
  ["import { readAtRestKey } from './at-rest.ts'"],
  [
    /  private async readDesktop\([\s\S]*?\n  }/,
    "  private async readDesktop(): Promise<ReadCredentialResult> { return { candidates: [] } }",
  ],
  [/Sign in to the WorkBuddy desktop app [\s\S]*?or run \/login/, "Run /login"],
  ["'}), then retry.", "'}, then retry."],
  [": ${text.slice(0, 160)}"],
]);

// Identify Pi, not the official app, and leave channel checks and prompt text intact.
patch("upstream.ts", [
  [
    /\/\*\*\n \* The chat channel's user agent[\s\S]*?export const APP_VERSION = .+/,
    "export const CLIENT_UA = 'pi-provider-workbuddy/0.2.0'\nexport const PRODUCT_UA = CLIENT_UA",
  ],
]);
for (const file of ["wire.ts", "client.ts"]) {
  patch(file, [[/^ +'(Origin|Referer|X-Requested-With)': .+\n/gm]]);
}
patch("client.ts", [
  [
    /\/\*\*\n \* System-prompt openings[\s\S]*?(?=\/\*\* Guarantee the conversation)/,
  ],
  ["  neutralizeChannelFingerprints(obj)\n"],
]);

// A model-only re-registration after login would drop OAuth and the stream handler.
patch("index.ts", [
  [
    /pi\.registerProvider\(PROVIDER_IDS\[region2\],[\s\S]*?\n            }\)/,
    "registerRegion(region2, models2)",
  ],
]);
