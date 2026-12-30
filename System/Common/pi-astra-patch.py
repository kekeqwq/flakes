"""Expose Codex Astra modes in the bundled CLI and SDK, not public OpenAI."""
from pathlib import Path


def patch(file, old, new):
    path = Path('packages', file + '.ts')
    source = path.read_text()
    if source.count(old) != 1:
        raise SystemExit(f'Pi Astra patch drift: {path}: {old}')
    path.write_text(source.replace(old, new))


ai = 'ai/src/'
cli = 'coding-agent/src/'
tui = cli + 'modes/interactive/'
schema = ai + 'providers/model-schema'
for file in (schema, ai + 'models', cli + 'cli/args'):
    patch(file, '"xhigh", "max"]', '"xhigh", "max", "ultra", "persistent"]')
patch(schema, 'max: opt(ThinkingLevelMapValueSchema),', '''max: opt(ThinkingLevelMapValueSchema),
		ultra: opt(ThinkingLevelMapValueSchema),
		persistent: opt(ThinkingLevelMapValueSchema),''')
patch('agent/src/types', '"xhigh" | "max";', '"xhigh" | "max" | "ultra" | "persistent";')
patch(cli + 'cli/args', 'high, xhigh, max\n', 'high, xhigh, max, ultra, persistent (model-dependent)\n')
for file in ('thinking-selector', 'settings-selector'):
    patch(tui + 'components/' + file, 'max: "Maximum reasoning",', '''max: "Maximum reasoning",
	ultra: "Astra: xhigh with optional independent review",
	persistent: "Astra: long-running reasoning",''')
patch(tui + 'theme/theme', 'case "max":', 'case "ultra":\n\t\t\tcase "persistent":\n\t\t\tcase "max":')

# The upstream effort catalogue stops at max. Restrict the extra modes to the
# subscription route, including the three aliases in pi-chatgpt-account-3.ts.
patch(ai + 'models', 'const mapped = model.thinkingLevelMap?.[level];', r'''if (level === "ultra" || level === "persistent") {
			return model.api === "openai-codex-responses" && model.id === "gpt-6.3-astra" &&
				/^openai-codex(?:-account-[234])?$/.test(model.provider) &&
				model.baseUrl === "https://chatgpt.com/backend-api" && model.thinkingLevelMap?.[level] !== null;
		}
		const mapped = model.thinkingLevelMap?.[level];''')
# Codex ModelInfo::resolve_reasoning_effort, Astra multi_agent_reasoning_effort=xhigh.
# Resolve before Pi records providerThinkingLevel and constructs configuration_update.
codex = ai + 'api/openai-codex-responses'
patch(codex, '"xhigh" | "max";', '"xhigh" | "max" | "ultra" | "persistent";')
patch(codex, 'if (reasoningEffort === "none") {', '''if (reasoningEffort === "persistent" || reasoningEffort === "ultra") {
		if (clampThinkingLevel(model, reasoningEffort) !== reasoningEffort) throw new Error("Unsupported Codex mode");
		return reasoningEffort === "persistent" ? "disabled" : "xhigh";
	}
	if (reasoningEffort === "none") {''')
# Keep usage accounting in sync with the actual request after extension hooks.
patch(codex, 'const websocketRequestId = codexSessionId || uuidv7();', '''if (body.service_tier !== options?.serviceTier) options = { ...options, serviceTier: body.service_tier };
			const websocketRequestId = codexSessionId || uuidv7();''')

# Preserve the narrower effort types accepted by other providers.
simple = ai + 'api/simple-options'
patch(simple, 'Exclude<ThinkingLevel, "xhigh" | "max">', 'Exclude<ThinkingLevel, "xhigh" | "max" | "ultra" | "persistent">')
patch(simple, 'effort === "max" ? "high"', 'effort === "max" || effort === "ultra" || effort === "persistent" ? "high"')
for api in ('azure-openai-responses', 'openai-completions', 'openai-responses'):
    patch(ai + 'api/' + api, 'clampedReasoning === "off" ? undefined : clampedReasoning;',
          'clampedReasoning === "off" || clampedReasoning === "ultra" || clampedReasoning === "persistent" ? undefined : clampedReasoning;')
patch(ai + 'api/bedrock-converse-stream', 'options.reasoning === "max" ? "high"',
      'options.reasoning === "max" || options.reasoning === "ultra" || options.reasoning === "persistent" ? "high"')
for value in ('16384', '"max"', '"high"'):
    patch(ai + 'api/bedrock-converse-stream', f'max: {value},', f'max: {value}, ultra: {value}, persistent: {value},')
patch(ai + 'api/google-shared', 'Exclude<ThinkingLevel, "max">', 'Exclude<ThinkingLevel, "max" | "ultra" | "persistent">')
