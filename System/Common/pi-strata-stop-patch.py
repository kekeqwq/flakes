"""Expose Pi's router client as /llm. Keep the strata login and session provider ID."""

import json
import sys
from pathlib import Path

src = Path(sys.argv[1]) / "packages/coding-agent/src"
muse = json.loads(Path(sys.argv[2]).read_text())["muse"]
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
    ('name: "llama.cpp', 'name: "LLM router'),
    ('message: "llama.cpp server URL"', 'message: "LLM router URL"'),
    ('LLAMA_BASE_URL', 'STRATA_BASE_URL'),
    ('LLAMA_API_KEY', 'STRATA_API_KEY'),
])
patch(src / "modes/interactive/interactive-mode.ts", [
    ('providerId === "llama.cpp"', 'providerId === "strata"'),
    ('No llama.cpp models are available. Use /llama to download or load',
     'No local models are available. Use /llm to load'),
    ('select a llama.cpp model', 'select a local model'),
])
patch(router / "client.ts", [
    ('reach llama.cpp server', 'reach LLM router'),
    ('llama.cpp returned', 'LLM router returned'),
    ('llama.cpp router mode', 'multi-model router mode'),
    ('llama.cpp SSE', 'LLM router SSE'),
])

# The PC only accepts explicit loading from its fixed catalog, one at a time.
patch(router / "ui.ts", [
    ('const sorted = classifyLlamaModels(models)',
     'const pc = isPcRouter(serverUrl);\n\t\tconst sorted = classifyLlamaModels(models)'),
    ('{ value: DOWNLOAD_VALUE, label: "Download model…", description: "Hugging Face owner/repository[:quant]" },',
     '...(pc ? [] : [{ value: DOWNLOAD_VALUE, label: "Download model…", description: "Hugging Face owner/repository[:quant]" }]),'),
    ('"llama.cpp models", [new Text', '"LLM models", [new Text'),
    ('"llama.cpp models",', 'pc ? "PC · LLM" : "LLM models",'),
    ('"load/unload/download"', 'pc ? "load/unload" : "load/unload/download"'),
    ('`llama.cpp unavailable', '`LLM router unavailable'),
])
path = router / "ui.ts"
path.write_text('import { isPcRouter } from "./pc-sync.ts";\n' + path.read_text())

path = router / "index.ts"
patch(path, [
    ('LLAMA_BASE_URL', 'STRATA_BASE_URL'),
    ('Configure llama.cpp with /login', 'Configure the LLM router with /login'),
    ('The llama.cpp server needs', 'The server needs'),
    ('"Keep loaded and load",', '...(isPcRouter(client.serverUrl) ? [] : ["Keep loaded and load"]),'),
    ('"/llama is available in interactive mode"', '"/llm is available in interactive mode"'),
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
new = '''	pi.registerCommand("llm", {
		description: "Manage local models (/llm stop unloads all)",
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
				ctx.ui.notify("Usage: /llm or /llm stop", "warning");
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
						ctx.ui.notify(targets.length ? "All models unloaded; router remains online." :
							"No models are loaded; router remains online.", "info");
					}
				} catch (error) {
					ctx.ui.notify(`Could not confirm model unload: ${connectionErrorMessage(error)}`, "error");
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
		if (!model) modelFallbackMessage = "No PC model ready. Use /llm to load one.";
		else if (hasExistingSession && sessionModel && sessionModel.modelId !== model.id)
			modelFallbackMessage = `Session used ${sessionModel.provider}/${sessionModel.modelId}. Following the loaded PC model ${model.provider}/${model.id}.`;
		else modelFallbackMessage = undefined;
	} else if (!model) {
		const result = await findInitialModel({'''
assert source.count(old) == 1, "Pi initial model fallback changed"
path.write_text(source.replace(old, new))

# Remember explicit interactive choices even before the first prompt. Do not
# persist session restoration, CLI overrides or extension-driven worker sync.
# Ordinary selection must not expand enabledModels as Ctrl+S can do.
patch(src / "modes/interactive/interactive-mode.ts", [
    ('await this.session.setModel(model, { persist: false });',
     'await this.session.setModel(model, { persist: false });\n\t\t\t\tthis.settingsManager.setDefaultModelAndProvider(model.provider, model.id);'),
    ('await this.session.setModel(model, { persist });',
     'await this.session.setModel(model, { persist });\n\t\t\t\t\tif (!persist) this.settingsManager.setDefaultModelAndProvider(model.provider, model.id);'),
    ('this.session.cycleModel(direction);', 'this.session.cycleModel(direction, { persist: true });'),
    ('this.session.cycleThinkingLevel();', 'this.session.cycleThinkingLevel({ persist: true });'),
    ('this.session.setThinkingLevel(level, { persist });', 'this.session.setThinkingLevel(level, { persist: true });'),
])

# Keep native manual/automatic compaction, authorization and checkpointing.
# Scope the lower effort and token budget to one summary request, not the
# selected model, its regular tool calls, or other providers.
path = src / "core/agent-session.ts"
source = 'import { isPcRouter } from "../extensions/llama/pc-sync.ts";\n' + path.read_text()
start = source.index('\tprivate async _runDefaultCompaction(')
end = source.index('\n\tprivate _clearManualCompactionState(', start)
block = source[start:end]
old = '\t\treturn compact(\n\t\t\tpreparation,\n\t\t\trequest.model,'
assert block.count(old) == 1, "Pi compaction model request changed"
block = block.replace(old, f'''\t\tconst muse = request.model.provider === "strata" && request.model.api === "openai-completions" &&
\t\t\trequest.model.id === {json.dumps(muse)} && isPcRouter(request.model.baseUrl);
\t\tconst summaryModel = muse ? {{
\t\t\t...request.model,
\t\t\tmaxTokens: Math.min(request.model.maxTokens, 16384),
\t\t\tsamplingParams: {{ ...request.model.samplingParams, reasoning_budget_tokens: 2048 }},
\t\t}} : request.model;
\t\tconst result = await compact(
\t\t\tpreparation,
\t\t\tsummaryModel,''')
old = '\t\t\trequest.thinkingLevel,'
assert block.count(old) == 1, "Pi compaction thinking request changed"
block = block.replace(old, '\t\t\tmuse ? "low" : request.thinkingLevel,')
old = '\t\t);\n\t}'
assert block.count(old) == 1, "Pi compaction result changed"
block = block.replace(old, '\t\t);\n\t\tif (muse && !result.summary.trim()) throw new Error("Muse compaction returned an empty summary");\n\t\treturn result;\n\t}')
path.write_text(source[:start] + block + source[end:])
