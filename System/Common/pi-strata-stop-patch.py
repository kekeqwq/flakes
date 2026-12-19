"""Use Pi's built-in router client for Strata, not a second inference runtime."""

import sys
from pathlib import Path

src = Path(sys.argv[1]) / "packages/coding-agent/src"
router = src / "extensions/llama"


def patch(path, replacements):
    source = path.read_text()
    for old, new in replacements:
        assert old in source, f"Pi {path.name} changed: {old}"
        source = source.replace(old, new)
    path.write_text(source)


# Keep upstream module paths, protocol types and library names intact. The
# built-in name, provider key, /login, credentials and interactive checks agree.
patch(src / "extensions/index.ts", [('name: "llama.cpp"', 'name: "strata"')])
patch(router / "provider.ts", [
    ('LLAMA_PROVIDER_ID = "llama.cpp"', 'LLAMA_PROVIDER_ID = "strata"'),
    ('name: "llama.cpp', 'name: "Strata'),
    ('message: "llama.cpp server URL"', 'message: "Strata server URL"'),
    ('LLAMA_BASE_URL', 'STRATA_BASE_URL'),
    ('LLAMA_API_KEY', 'STRATA_API_KEY'),
])
patch(src / "modes/interactive/interactive-mode.ts", [
    ('providerId === "llama.cpp"', 'providerId === "strata"'),
    ('No llama.cpp models are available. Use /llama to download or load',
     'No Strata models are available. Use /strata to load'),
    ('select a llama.cpp model', 'select a Strata model'),
])
patch(router / "client.ts", [
    ('reach llama.cpp server', 'reach Strata server'),
    ('llama.cpp returned', 'Strata returned'),
    ('llama.cpp router mode', 'Strata router mode'),
    ('llama.cpp SSE', 'Strata SSE'),
])

# The PC only accepts explicit loading from its fixed catalog, one at a time.
patch(router / "ui.ts", [
    ('const sorted = classifyLlamaModels(models)',
     'const pc = isPcRouter(serverUrl);\n\t\tconst sorted = classifyLlamaModels(models)'),
    ('{ value: DOWNLOAD_VALUE, label: "Download model…", description: "Hugging Face owner/repository[:quant]" },',
     '...(pc ? [] : [{ value: DOWNLOAD_VALUE, label: "Download model…", description: "Hugging Face owner/repository[:quant]" }]),'),
    ('"llama.cpp models", [new Text', '"Strata models", [new Text'),
    ('"llama.cpp models",', 'pc ? "PC · Strata HIP" : "Strata models",'),
    ('"load/unload/download"', 'pc ? "load/unload" : "load/unload/download"'),
    ('`llama.cpp unavailable', '`Strata unavailable'),
])
path = router / "ui.ts"
path.write_text('import { isPcRouter } from "./pc-sync.ts";\n' + path.read_text())

path = router / "index.ts"
patch(path, [
    ('LLAMA_BASE_URL', 'STRATA_BASE_URL'),
    ('Configure llama.cpp with /login', 'Configure Strata with /login'),
    ('The llama.cpp server needs', 'The server needs'),
    ('"Keep loaded and load",', '...(isPcRouter(client.serverUrl) ? [] : ["Keep loaded and load"]),'),
    ('"/llama is available in interactive mode"', '"/strata is available in interactive mode"'),
])
source = 'import { installPcSync, isPcRouter } from "./pc-sync.ts";\n' + path.read_text()
old = "pi.registerProvider(provider.provider);"
assert source.count(old) == 1, "Pi llama.cpp registration changed"
source = source.replace(old, old + "\n\tconst followPc = installPcSync(pi);")
old = "\t\treturn current;"
assert source.count(old) == 1, "Pi /llama catalog sync changed"
source = source.replace(old, "\t\tawait followPc(ctx);\n" + old)
old = '''	pi.registerCommand("llama", {
		description: "Manage llama.cpp router models",
		handler: async (_args, ctx) => {'''
new = '''	pi.registerCommand("strata", {
		description: "Manage Strata models (/strata stop unloads all)",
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
				ctx.ui.notify("Usage: /strata or /strata stop", "warning");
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
						ctx.ui.notify(targets.length ? "All Strata models unloaded; router remains online." :
							"No Strata models are loaded; router remains online.", "info");
					}
				} catch (error) {
					ctx.ui.notify(`Could not confirm Strata stopped: ${connectionErrorMessage(error)}`, "error");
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
		modelFallbackMessage = model ? undefined : "No PC model ready. Use /strata to load one.";
	} else if (!model) {
		const result = await findInitialModel({'''
assert source.count(old) == 1, "Pi initial model fallback changed"
path.write_text(source.replace(old, new))
