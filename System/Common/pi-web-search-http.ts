import type { AgentToolUpdateCallback } from "@earendil-works/pi-coding-agent";
import { STATUS_CODES } from "node:http";
import { setTimeout as delay } from "node:timers/promises";
import { getGlobalDispatcher } from "undici";

const idleMs = 15 * 60_000;
const backoff = [1_000, 2_000, 4_000];
const transientStatus = new Set([408, 500, 502, 503, 504]);
const transientCodes = new Map([
  ["UND_ERR_BODY_TIMEOUT", "no response data for 15 min"],
  ["UND_ERR_HEADERS_TIMEOUT", "no response headers within 15 min"],
  ["UND_ERR_CONNECT_TIMEOUT", "connection timed out"],
  ["UND_ERR_SOCKET", "socket closed"],
  ["ERR_STREAM_PREMATURE_CLOSE", "stream ended before completion"],
  ["ECONNRESET", "connection reset"],
  ["ECONNREFUSED", "connection refused"],
  ["EPIPE", "broken pipe"],
  ["ETIMEDOUT", "network timeout"],
  ["EAI_AGAIN", "temporary DNS failure"],
  ["ENETUNREACH", "network unreachable"],
  ["EHOSTUNREACH", "host unreachable"],
]);

class SearchHttpError extends Error {
  readonly status: number;
  readonly retryAfterMs: number;

  constructor(response: Response) {
    const status = response.status;
    super(`HTTP ${status} ${STATUS_CODES[status] ?? "search request failed"}`);
    this.status = status;
    const after = response.headers.get("retry-after") ?? "";
    this.retryAfterMs = /^\d+$/.test(after)
      ? Number(after) * 1000
      : Math.max(0, Date.parse(after) - Date.now()) || 0;
  }
}

// Decorate Pi's active dispatcher per request. Keep proxy/NO_PROXY selection,
// connection pooling and TLS; never install a process-wide dispatcher or timer.
const searchFetch: typeof fetch = async (input, init) => {
  const dispatcher = getGlobalDispatcher().compose(
    (dispatch) => (options, handler) =>
      dispatch(
        { ...options, headersTimeout: idleMs, bodyTimeout: idleMs },
        handler,
      ),
  );
  const options = { ...init, dispatcher };
  const response = await globalThis.fetch(input, options);
  if (!response.ok) {
    // Neither log nor pass a remote error body (possibly containing secrets) to Pi.
    await response.body?.cancel().catch(() => {});
    throw new SearchHttpError(response);
  }
  return response;
};

function classify(error: Error) {
  if (error instanceof SearchHttpError) {
    return {
      retry: transientStatus.has(error.status) && error.retryAfterMs <= 60_000,
      reason: error.message,
    };
  }
  // Undici wraps stream errors in TypeError("terminated"). Only show the
  // underlying code, never raw causes, URLs, headers, socket details or stacks.
  let current: unknown = error;
  for (let depth = 0; depth < 5; depth++) {
    if (!current || typeof current !== "object") break;
    const { code, name, cause } = current as NodeJS.ErrnoException;
    current = cause;
    if (
      name === "AbortError" ||
      code === "ABORT_ERR" ||
      code === "UND_ERR_ABORTED"
    ) {
      return { retry: false, reason: "Search cancelled" };
    }
    if (typeof code === "string" && /^[A-Z][A-Z0-9_]{1,63}$/.test(code)) {
      const message = transientCodes.get(code);
      return {
        retry: !!message,
        reason: message ? `${code}: ${message}` : code,
      };
    }
  }
  if (error instanceof TypeError && error.message === "terminated") {
    return {
      retry: !error.cause,
      reason: "Response stream terminated (no transport error code)",
    };
  }
  return { retry: false, reason: error.message };
}

// Recreate the provider parser as well as the request: partial deltas and
// citations from a failed stream must never be spliced into the next answer.
export async function withSearchRetries<T>(
  signal: AbortSignal,
  onUpdate: AgentToolUpdateCallback | undefined,
  attempt: (request: typeof fetch) => Promise<T>,
): Promise<T> {
  for (let retries = 0; ; retries++) {
    signal.throwIfAborted();
    try {
      const result = await attempt(searchFetch);
      signal.throwIfAborted();
      return result;
    } catch (error) {
      signal.throwIfAborted();
      if (!(error instanceof Error)) throw error;
      const { retry, reason } = classify(error);
      if (!retry || retries === backoff.length) {
        const count = retries ? ` (after ${retries + 1} attempts)` : "";
        throw new Error(`${reason}${count}`);
      }
      const wait = Math.max(
        backoff[retries],
        error instanceof SearchHttpError ? error.retryAfterMs : 0,
      );
      const text = `${reason}. Retry ${retries + 1}/${backoff.length} in ${Math.ceil(wait / 1000)}s…`;
      onUpdate?.({
        content: [{ type: "text", text }],
        details: { retry: retries + 1 },
      });
      await delay(wait, undefined, { signal });
    }
  }
}
