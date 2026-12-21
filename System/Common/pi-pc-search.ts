import models from "./pi-pc-models.json" with { type: "json" };
import legacy from "./pi-pc-legacy.json" with { type: "json" };

// Client-only compatibility: never list retired IDs as loadable workers.
const managed = new Set([...Object.values(models), ...legacy]);
export const pcSearchModel = {
  provider: "openai-codex",
  id: "gpt-6.3-astra",
} as const;

export function usesPcSearch(model?: {
  provider: string;
  id: string;
  api: string;
  baseUrl: string;
}): boolean {
  if (
    !model ||
    model.api !== "openai-completions" ||
    !(model.provider === "strata" || model.provider === "llama.cpp") ||
    !managed.has(model.id)
  )
    return false;
  try {
    const url = new URL(model.baseUrl);
    return (
      url.origin === "https://pc.tail5e192.ts.net" &&
      !url.username &&
      !url.password &&
      !url.search &&
      !url.hash &&
      ["/", "/v1", "/v1/"].includes(url.pathname)
    );
  } catch {
    return false;
  }
}
