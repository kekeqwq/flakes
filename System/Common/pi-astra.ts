import { randomUUID } from "node:crypto";
import { readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import {
  getAgentDir,
  type ExtensionAPI,
  type ExtensionContext,
} from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";

const status = "astra-speed";
const review = "astra_review";
function account(model: ExtensionContext["model"]) {
  if (
    model?.id === "gpt-6.3-astra" &&
    model.api === "openai-codex-responses" &&
    model.baseUrl === "https://chatgpt.com/backend-api" &&
    /^openai-codex(?:-account-[234])?$/.test(model.provider)
  )
    return model.provider;
}

// Separate account preferences: do not opt a different subscription into Fast.
function preference(id: string) {
  return join(getAgentDir(), `astra-speed-${id}`);
}
function remember(id: string, fast: boolean) {
  const file = preference(id);
  const tmp = `${file}.${randomUUID()}`;
  try {
    writeFileSync(tmp, fast ? "fast" : "standard", { mode: 0o600, flag: "wx" });
    renameSync(tmp, file);
  } finally {
    rmSync(tmp, { force: true });
  }
}

export default function (pi: ExtensionAPI) {
  let speeds = new Map<string, boolean>();
  const inherited = new Map<string, boolean>();
  let fresh = false;
  let allowReview = false;
  let reviewed = false;
  function fast(id: string) {
    if (speeds.has(id)) return speeds.get(id)!;
    if (fresh && !inherited.has(id)) {
      try {
        inherited.set(id, readFileSync(preference(id), "utf8") === "fast");
      } catch {
        inherited.set(id, false);
      }
    }
    return inherited.get(id) ?? false;
  }
  function snapshot(id: string, value: boolean) {
    speeds.set(id, value);
    pi.appendEntry(status, { id, fast: value });
  }
  function render(ctx: ExtensionContext, id = account(ctx.model)) {
    ctx.ui.setStatus(
      status,
      id ? (fast(id) ? "⚡ Fast" : "Standard") : undefined,
    );
  }
  function restore(ctx: ExtensionContext) {
    speeds = new Map();
    inherited.clear();
    fresh = ctx.mode === "tui";
    for (const entry of ctx.sessionManager.getBranch()) {
      if (entry.type === "message" || entry.type === "compaction")
        fresh = false;
      if (entry.type !== "custom" || entry.customType !== status) continue;
      const data = entry.data as { id?: string; fast?: boolean } | undefined;
      if (typeof data?.id === "string" && typeof data.fast === "boolean")
        speeds.set(data.id, data.fast);
    }
    render(ctx);
  }
  pi.on("session_start", (_, ctx) => {
    allowReview = false;
    restore(ctx);
  });
  pi.on("session_tree", (_, ctx) => restore(ctx));
  pi.on("model_select", (event, ctx) =>
    render(ctx, account(event.model) ?? ""),
  );
  pi.registerCommand("fast", {
    description:
      "Astra speed: /fast [on|off|status] (Fast consumes more quota)",
    handler: async (args, ctx) => {
      const id = account(ctx.model);
      if (!id)
        return ctx.ui.notify(
          "Fast requires ChatGPT Codex GPT-6.3 Astra",
          "warning",
        );
      const action = args.trim().toLowerCase();
      if (!["", "on", "off", "status"].includes(action))
        return ctx.ui.notify("/fast [on|off|status]", "warning");
      if (action !== "status") {
        if (!ctx.isIdle())
          return ctx.ui.notify(
            "Wait for the current turn to finish",
            "warning",
          );
        const value = action ? action === "on" : !fast(id);
        remember(id, value);
        snapshot(id, value);
      }
      render(ctx);
      ctx.ui.notify(
        fast(id) ? "⚡ Fast requested · increased quota usage" : "Standard",
        "info",
      );
    },
  });
  pi.on("before_provider_request", (event, ctx) => {
    const id = account(ctx.model);
    const body = event.payload as { model?: string; service_tier?: string };
    if (
      id &&
      fast(id) &&
      body?.model === ctx.model?.id &&
      body.service_tier === undefined
    )
      return { ...body, service_tier: "priority" };
  });

  pi.on("before_agent_start", (event, ctx) => {
    const id = account(ctx.model);
    if (id && !speeds.has(id)) snapshot(id, fast(id));
    fresh = false;
    reviewed = false;
    render(ctx);
    const opts = event.systemPromptOptions;
    const ultra = id && pi.getThinkingLevel() === "ultra";
    delete opts.sections["astra-persistent"];
    if (id && pi.getThinkingLevel() === "persistent") {
      // Astra advertises a 86400-second root-turn budget. No background
      // continuations, automatic renewals or changes to Pi's cancellation.
      const deadline = new Date(Date.now() + 86400_000).toISOString();
      opts.sections["astra-persistent"] =
        `Persistent: work through the requested task and verify the result. This turn's advisory UTC deadline is ${deadline}. Finish as soon as done. Stop for cancellation, missing input or permission, or at the deadline; report incomplete work. Do not wait out the budget.`;
    }
    // Pi re-runs prepareLoadout before each model request. Never modify the
    // active tool set, CLI exclusions, Codemode or restored session loadouts.
    allowReview = Boolean(ultra && opts.selectedTools.includes(review));
    delete opts.sections[review];
    if (allowReview) {
      opts.sections[review] =
        "For a difficult task, delegate one independent analysis or cross-check to astra_review when useful. Supply only the necessary non-secret facts. Check its answer yourself. Skip it for simple tasks.";
    }
  });
  // Pi adaptation of Ultra: an isolated, tool-free second opinion. No prompt
  // replay, credentials in subprocesses, recursive delegation or provider fallback.
  pi.registerTool({
    name: review,
    label: "Astra review",
    exposure: "model-only",
    prepareLoadout: () =>
      allowReview ? undefined : { hiddenDeclarations: [review] },
    description:
      "Ask an independent Astra reviewer a self-contained question. No history, files or tools. Once per Ultra turn; consumes extra quota.",
    parameters: Type.Object({
      question: Type.String({ minLength: 1, maxLength: 12000 }),
    }),
    async execute(_call, { question }, signal, _update, ctx) {
      const model = ctx.model;
      const id = account(model);
      if (
        !allowReview ||
        !model ||
        !id ||
        pi.getThinkingLevel() !== "ultra" ||
        reviewed
      )
        throw new Error("Astra review unavailable");
      signal?.throwIfAborted();
      reviewed = true;
      const answer = await ctx.modelRegistry.complete(
        model,
        {
          systemPrompt:
            "Independently analyse the question. Give a concise checkable answer and uncertainties. You have no tools.",
          messages: [
            { role: "user", content: question, timestamp: Date.now() },
          ],
        },
        {
          signal,
          reasoningEffort: "xhigh",
          serviceTier: fast(id) ? "priority" : undefined,
          maxTokens: 8192,
          cacheRetention: "none",
        },
      );
      signal?.throwIfAborted();
      const text = answer.content
        .flatMap((block) => (block.type === "text" ? [block.text] : []))
        .join("\n");
      if (answer.stopReason !== "stop" || !text.trim())
        throw new Error("Astra review did not complete");
      return {
        content: [{ type: "text", text }],
        details: { usage: answer.usage },
      };
    },
  });
}
