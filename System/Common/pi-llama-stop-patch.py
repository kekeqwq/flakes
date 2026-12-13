"""Add a stop action to Pi's built-in llama.cpp router command."""

import sys
from pathlib import Path

path = Path(sys.argv[1]) / "packages/coding-agent/src/extensions/llama/index.ts"
source = path.read_text()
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
