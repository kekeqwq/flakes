import type {
  ExtensionAPI,
  ExtensionContext,
} from "@earendil-works/pi-coding-agent";

const labels: Record<string, string> = {
  "openai-codex": "Codex #1",
  "openai-codex-account-2": "Codex #2",
  "openai-codex-account-3": "Codex #3",
  "openai-codex-account-4": "Codex #4",
};
const providers = Object.keys(labels);
const quotaStatus = "chatgpt-quota-inline";
const refreshMs = 5 * 60_000;
const warnAt = 20;

type Window = { id: string; label: string; remaining: number; reset?: number };
type Quota = { windows: Window[]; blocked: boolean };
type Result = { at: number; text: string; quota?: Quota };

function positiveInt(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0;
}

function windowLabel(seconds: unknown, fallback: string) {
  if (!positiveInt(seconds)) return fallback;
  if (seconds % 86400 === 0) return `${seconds / 86400}d`;
  if (seconds % 3600 === 0) return `${seconds / 3600}h`;
  if (seconds % 60 === 0) return `${seconds / 60}m`;
  return `${seconds}s`;
}

export function parseQuota(
  body: { rate_limit?: unknown } | null,
): Quota | undefined {
  const limit = body?.rate_limit as Record<string, unknown> | undefined;
  const windows: Window[] = [];
  for (const id of ["primary", "secondary"]) {
    const window = limit?.[`${id}_window`] as
      Record<string, unknown> | null | undefined;
    const used = window?.used_percent;
    if (
      typeof used !== "number" ||
      !Number.isFinite(used) ||
      used < 0 ||
      used > 100
    )
      continue;
    const reset = window?.reset_at;
    windows.push({
      id,
      label: windowLabel(window?.limit_window_seconds, id),
      remaining: 100 - used,
      reset: positiveInt(reset) && reset < 8.64e12 ? reset * 1000 : undefined,
    });
  }
  const blocked = limit?.limit_reached === true;
  return windows.length || blocked ? { windows, blocked } : undefined;
}

function accountId(token: string): string | undefined {
  try {
    const payload = JSON.parse(
      Buffer.from(token.split(".")[1], "base64url").toString("utf8"),
    );
    const id = payload?.["https://api.openai.com/auth"]?.chatgpt_account_id;
    if (typeof id === "string" && /^[A-Za-z0-9_-]+$/.test(id)) return id;
  } catch {
    /* Not a Codex token with an account claim. */
  }
}

function percentLeft(remaining: number) {
  return `${remaining > 0 && remaining < 1 ? "<1" : Math.floor(remaining)}%`;
}

function describe(quota: Quota) {
  const parts = quota.windows.map(
    ({ label, remaining, reset }) =>
      `${label} ${percentLeft(remaining)} left${reset ? ` (reset ${new Date(reset).toLocaleString()})` : ""}`,
  );
  if (quota.blocked) parts.push("limit reached");
  return parts.join(" · ");
}

function footerLimits(quota: Quota | undefined) {
  // Match the actual duration, not the position: a weekly-only plan can put 7d in primary.
  return ["5h", "7d"]
    .map((label) => {
      const window = quota?.windows.find((w) => w.label === label);
      return `${label} ${window ? percentLeft(window.remaining) : "—"}`;
    })
    .join(" · ");
}

export default function (pi: ExtensionAPI) {
  const stop = new AbortController();
  const cache = new Map<string, Result>();
  const pending = new Map<string, Promise<Result>>();
  const warned = new Map<string, string>();

  function isOAuth(ctx: ExtensionContext, provider: string) {
    const model = ctx.modelRegistry
      .getAll()
      .find((model) => model.provider === provider);
    return !!model && ctx.modelRegistry.isUsingOAuth(model);
  }

  async function read(
    ctx: ExtensionContext,
    provider: string,
  ): Promise<Result> {
    const result = (text: string, quota?: Quota): Result => ({
      at: Date.now(),
      text,
      quota,
    });
    if (!isOAuth(ctx, provider)) return result("not signed in with ChatGPT");
    try {
      const auth = await ctx.modelRegistry.getProviderAuth(provider);
      const token = auth?.source === "OAuth" ? auth.auth.apiKey : undefined;
      const id = token && accountId(token);
      if (!id) return result("Codex sign-in unavailable");
      const response = await fetch(
        "https://chatgpt.com/backend-api/wham/usage",
        {
          headers: {
            Authorization: `Bearer ${token}`,
            "ChatGPT-Account-Id": id,
            Accept: "application/json",
          },
          redirect: "error",
          signal: AbortSignal.any([stop.signal, AbortSignal.timeout(8_000)]),
        },
      );
      if (!response.ok) {
        await response.body?.cancel();
        return result(`usage unavailable (HTTP ${response.status})`);
      }
      const quota = parseQuota(await response.json());
      return quota
        ? result(describe(quota), quota)
        : result("no quota reported");
    } catch {
      return result("usage query failed");
    }
  }

  async function refresh(
    ctx: ExtensionContext,
    provider: string,
    force = false,
  ) {
    if (!isOAuth(ctx, provider)) return read(ctx, provider);
    const active = pending.get(provider);
    if (active) return active;
    const previous = cache.get(provider);
    if (
      !force &&
      previous &&
      Date.now() - previous.at < refreshMs &&
      !previous.quota?.windows.some(
        ({ reset }) => reset && reset > previous.at && reset <= Date.now(),
      )
    )
      return previous;
    const request = read(ctx, provider).then((result) => {
      cache.set(provider, result);
      pending.delete(provider);
      if (!stop.signal.aborted && result.quota) {
        const { windows, blocked } = result.quota;
        const low = windows.filter(({ remaining }) => remaining <= warnAt);
        const fingerprint = JSON.stringify([
          blocked,
          low.map(({ id, reset, remaining }) => [id, reset, remaining === 0]),
        ]);
        if ((blocked || low.length) && warned.get(provider) !== fingerprint) {
          ctx.ui.notify(
            `${labels[provider]}: ${describe(result.quota)}`,
            "warning",
          );
        }
        warned.set(provider, fingerprint);
      }
      return result;
    });
    pending.set(provider, request);
    return request;
  }

  async function update(ctx: ExtensionContext, provider = ctx.model?.provider) {
    if (ctx.mode !== "tui" || stop.signal.aborted) return;
    if (!provider || !providers.includes(provider)) {
      ctx.ui.setStatus(quotaStatus, undefined);
      return;
    }
    const cached = isOAuth(ctx, provider) ? cache.get(provider) : undefined;
    ctx.ui.setStatus(quotaStatus, footerLimits(cached?.quota));
    const result = await refresh(ctx, provider);
    if (!stop.signal.aborted && ctx.model?.provider === provider) {
      ctx.ui.setStatus(
        quotaStatus,
        footerLimits(isOAuth(ctx, provider) ? result.quota : undefined),
      );
    }
  }

  pi.on("session_start", (_event, ctx) => {
    void update(ctx);
  });
  pi.on("model_select", (event, ctx) => {
    void update(ctx, event.model.provider);
  });
  pi.on("agent_settled", (_event, ctx) => {
    void update(ctx);
  });
  pi.on("session_shutdown", () => {
    stop.abort();
  });

  pi.registerCommand("quota", {
    description: "Check quota for the four Codex accounts",
    async handler(_args, ctx) {
      if (!ctx.hasUI) return;
      const results = await Promise.all(
        providers.map((provider) => refresh(ctx, provider, true)),
      );
      if (stop.signal.aborted) return;
      ctx.ui.notify(
        results
          .map(({ text }, i) => `${labels[providers[i]]}: ${text}`)
          .join("\n"),
      );
      const active = ctx.model?.provider;
      if (active && providers.includes(active)) await update(ctx, active);
    },
  });
}
