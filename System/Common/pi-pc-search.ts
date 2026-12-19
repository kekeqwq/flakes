// Only the managed PC models delegate web search to a separate provider.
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
    ![
      "unsloth/Qwen4",
      "AtomicChat-Qwen4",
      "qwen4-titan",
      "qwen4-atomic",
    ].includes(model.id)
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
