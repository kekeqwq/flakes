// Compiled alongside Pi's built-in router client. The PC, not a
// settings file shared between machines, owns the single worker selection.
import type { AuthResult } from "@earendil-works/pi-ai";
import type {
  ExtensionAPI,
  ExtensionContext,
} from "../../core/extensions/types.ts";
import type { ModelRuntime } from "../../core/model-runtime.ts";
import type { LlamaModelsResponse } from "./client.ts";

const provider = "strata";
const origin = "https://pc.tail5e192.ts.net";
const urls = new Set([origin, `${origin}/`, `${origin}/v1`, `${origin}/v1/`]);

export function isPcRouter(serverUrl: string) {
  return urls.has(serverUrl);
}

function pcAuth(result?: AuthResult) {
  return (
    urls.has(result?.auth.baseUrl ?? "") &&
    urls.has(result?.env?.STRATA_BASE_URL ?? origin)
  );
}

function pcModel(model: { provider: string; baseUrl: string }) {
  return model.provider === provider && urls.has(model.baseUrl);
}

// Pi initially restores extension providers from disk only. Refresh on a
// local-only client even if yesterday's worker is still cached. Never fall
// back to a cloud provider when a recorded local ID has gone away.
export async function pcStartup(
  runtime: ModelRuntime,
  requestedProvider: string | undefined,
) {
  // Old session entries and settings are immutable inputs, not files to edit.
  // Follow the live PC worker under its new ID, or leave the session unselected.
  const legacy = requestedProvider === "llama.cpp";
  if (
    requestedProvider
      ? !legacy && requestedProvider !== provider
      : runtime.getAvailableSnapshot().some((model) => !pcModel(model))
  )
    return;
  if (!runtime.hasConfiguredAuth(provider))
    return requestedProvider ? { model: undefined } : undefined;
  if (!pcAuth(await runtime.getAuth(provider)))
    return legacy ? { model: undefined } : undefined;
  if (process.env.PI_OFFLINE === undefined) {
    const result = await runtime.refresh({
      providers: [provider],
      signal: AbortSignal.timeout(4000),
    });
    if (result.aborted || result.errors.has(provider))
      return { model: undefined };
  }
  const models = runtime.getAvailableSnapshot().filter(pcModel);
  return { model: models.length === 1 ? models[0] : undefined };
}

export function installPcSync(pi: ExtensionAPI) {
  let timer: ReturnType<typeof setInterval> | undefined;
  let running: Promise<void> | undefined;
  let lifetime: AbortController | undefined;
  let status: string | undefined;

  function show(ctx: ExtensionContext, message?: string) {
    if (message === status) return;
    status = message;
    ctx.ui.setStatus("pc-strata", message);
  }

  async function follow(ctx: ExtensionContext, session: AbortSignal) {
    const previous = ctx.model;
    const idle = () =>
      !session.aborted &&
      ctx.isIdle() &&
      !ctx.hasPendingMessages() &&
      ctx.model === previous;
    // Pi 1.10's Agent substitutes a sentinel for an undefined initial model.
    const empty =
      !previous ||
      (previous.api === "unknown" &&
        previous.provider === "unknown" &&
        !previous.baseUrl);
    if (!idle() || (!empty && !pcModel(previous))) return;
    const registry = ctx.modelRegistry;
    if (!registry.getProviderAuthStatus(provider).configured) return;
    try {
      if (!pcAuth(await registry.getProviderAuth(provider)) || !idle()) return;
      const signal = AbortSignal.any([session, AbortSignal.timeout(4000)]);
      // Check only the public status. No prompts, credentials or load requests.
      const response = await fetch(`${origin}/models`, {
        signal,
        redirect: "error",
      });
      if (!response.ok) throw new Error("Router unavailable");
      const { data } = (await response.json()) as LlamaModelsResponse;
      const loaded = data.filter((m) => m.status.value === "loaded");
      if (!idle()) return;
      if (data.some((m) => m.status.value === "loading"))
        return show(ctx, "PC: loading…");
      if (loaded.length > 1) return show(ctx, "PC: multiple models · /strata");
      const id = loaded[0]?.id;
      // Refresh only on catalog changes: Pi gets the context, image and
      // thinking capabilities from /models and /props, and owns its cache.
      const cached = registry.getAvailable().filter(pcModel);
      if (id ? cached.length !== 1 || cached[0].id !== id : cached.length > 0) {
        const result = await registry.refresh({
          providers: [provider],
          signal,
        });
        if (!idle()) return;
        if (result.aborted || result.errors.has(provider))
          throw new Error("Catalog unavailable");
      }
      if (!id) return show(ctx, "PC: stopped · /strata");
      const model = registry.find(provider, id);
      if (!model || !pcModel(model)) return show(ctx, "PC: refreshing…");
      if (
        ctx.scopedModels.length &&
        !ctx.scopedModels.some((m) => pcModel(m.model) && m.model.id === id)
      )
        return show(ctx, "PC: outside model scope · /model");
      show(ctx);
      if (id === previous?.id || !idle()) return;
      if (!(await pi.setModel(model)))
        throw new Error("Cannot select PC model");
      if (!session.aborted) ctx.ui.notify(`PC: ${id}`, "info");
    } catch {
      if (idle()) show(ctx, "PC: sync unavailable · /strata");
    }
  }

  function sync(ctx: ExtensionContext) {
    if (!lifetime || lifetime.signal.aborted) return;
    return (running ??= follow(ctx, lifetime.signal).finally(() => {
      running = undefined;
    }));
  }

  pi.on("session_start", async (_, ctx) => {
    if (ctx.mode !== "tui" || process.env.PI_OFFLINE !== undefined) return;
    lifetime = new AbortController();
    timer = setInterval(() => sync(ctx), 5000);
    timer.unref();
    await sync(ctx);
  });
  pi.on("model_select", (_, ctx) => show(ctx));
  pi.on("input", async (_, ctx) => {
    await sync(ctx);
  });
  pi.on("session_shutdown", (_, ctx) => {
    lifetime?.abort();
    clearInterval(timer);
    show(ctx);
  });
  return sync;
}
