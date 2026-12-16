"""Patch Pi's built-in llama.cpp command and its local session selection."""

import sys
from pathlib import Path

src = Path(sys.argv[1]) / "packages/coding-agent/src"
path = src / "extensions/llama/index.ts"
source = 'import { installPcSync } from "./pc-sync.ts";\n' + path.read_text()
old = "pi.registerProvider(provider.provider);"
assert source.count(old) == 1, "Pi llama.cpp registration changed"
source = source.replace(old, old + "\n\tconst followPc = installPcSync(pi);")
old = "\t\treturn current;"
assert source.count(old) == 1, "Pi /llama catalog sync changed"
source = source.replace(old, "\t\tawait followPc(ctx);\n" + old)
old = '''		description: "Manage llama.cpp router models",
		handler: async (_args, ctx) => {'''
new = '''		description: "Manage llama.cpp router models (/llama stop unloads all)",
		getArgumentCompletions: (prefix) =>
			"stop".startsWith(prefix) ? [{ value: "stop", label: "stop", description: "Unload all router models" }] : null,
		handler: async (args, ctx) => {'''
assert source.count(old) == 1, "Pi /llama command declaration changed"
source = source.replace(old, new)
old = '''			const client = await configuredClient(ctx);
			if (!client) return;
			await showLlamaUi(ctx, async (ui) => {'''
new = '''			const action = args.trim();
			if (action && action !== "stop") {
				ctx.ui.notify("Usage: /llama or /llama stop", "warning");
				return;
			}
			if (action === "stop" && !ctx.isIdle()) {
				ctx.ui.notify("Wait for the current Pi turn to finish before unloading models.", "warning");
				return;
			}
			const client = await configuredClient(ctx);
			if (!client) return;
			if (action === "stop") {
				const signal = AbortSignal.timeout(60_000);
				const hasWorker = ({ status }: LlamaModelInfo) =>
					status.value === "loaded" || status.value === "sleeping" || status.value === "loading";
				try {
					const targets = (await client.list({ signal })).filter(hasWorker);
					const failures: string[] = [];
					for (const { id } of targets) {
						try {
							await client.unloadAndWait(id, signal);
						} catch {
							failures.push(id);
						}
					}
					const current = await client.list({ signal });
					const remaining = current.filter(hasWorker).map(({ id }) => id);
					await syncCatalog(ctx, client, current);
					if (remaining.length > 0 || failures.length > 0) {
						ctx.ui.notify(`Stop not confirmed for: ${[...new Set([...remaining, ...failures])].join(", ")}`, "warning");
					} else {
						ctx.ui.notify(targets.length ? "All llama.cpp models unloaded; router remains online." :
							"No llama.cpp models are loaded; router remains online.", "info");
					}
				} catch (error) {
					ctx.ui.notify(`Could not confirm llama.cpp stopped: ${connectionErrorMessage(error)}`, "error");
				}
				return;
			}
			await showLlamaUi(ctx, async (ui) => {'''
assert source.count(old) == 1, "Pi /llama command handler changed"
path.write_text(source.replace(old, new))

# A session_start listener alone is too late: Pi may already have picked a
# cloud model for an unavailable local ID, or exited with no models in print mode.
path = src / "core/sdk.ts"
source = 'import { pcStartup } from "../extensions/llama/pc-sync.ts";\n' + path.read_text()
old = '''	if (!model) {
		const result = await findInitialModel({'''
new = '''	const pc = !model && await pcStartup(modelRuntime,
		hasExistingSession && sessionModel ? sessionModel.provider : settingsManager.getDefaultProvider());
	if (pc) {
		model = pc.model;
		modelFallbackMessage = model ? undefined : "No PC model ready. Use /llama to load one.";
	} else if (!model) {
		const result = await findInitialModel({'''
assert source.count(old) == 1, "Pi initial model fallback changed"
path.write_text(source.replace(old, new))
