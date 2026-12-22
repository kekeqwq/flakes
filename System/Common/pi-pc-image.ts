import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const provider = "pc-image";
const id = "qwen-image-2.1";
const api = "pc-qwen-image-ssh";
const deployment: {
  endpoint: string;
  chatModels: string[];
  host: string;
  knownHosts: string;
  ssh: string;
} = JSON.parse("@deployment@");
const executor = "/etc/pc-qwen-image/execute";
const dimensions: Record<string, readonly [number, number]> = {
  "1:1": [1024, 1024],
  "2:3": [768, 1152],
  "3:2": [1152, 768],
  "9:16": [768, 1344],
  "16:9": [1344, 768],
  "3:4": [864, 1152],
  "4:3": [1152, 864],
};

function runJob(request: string, signal?: AbortSignal): Promise<Buffer> {
  if (signal?.aborted)
    return Promise.reject(new Error("Image request cancelled"));
  return new Promise((resolve, reject) => {
    const local = existsSync(executor);
    const args = local
      ? []
      : [
          "-T",
          "-o",
          "BatchMode=yes",
          "-o",
          "StrictHostKeyChecking=yes",
          "-o",
          `UserKnownHostsFile=${deployment.knownHosts}`,
          "-o",
          "GlobalKnownHostsFile=/dev/null",
          "-o",
          `HostKeyAlias=${deployment.host}`,
          "-o",
          "UpdateHostKeys=no",
          "-o",
          "ConnectTimeout=8",
          "-o",
          "ServerAliveInterval=10",
          "-o",
          "ServerAliveCountMax=3",
          `keke@${deployment.host}`,
          executor,
        ];
    const child = spawn(local ? executor : deployment.ssh, args, {
      stdio: ["pipe", "pipe", "pipe"],
    });
    const chunks: Buffer[] = [];
    let bytes = 0;
    let stderr = "";
    let failure: Error | undefined;
    let killTimer: ReturnType<typeof setTimeout> | undefined;
    const stop = (error: Error) => {
      if (failure) return;
      failure = error;
      // EOF requests cancellation; leave the transport open for PC-side restoration.
      child.stdin.end();
      killTimer = setTimeout(() => child.kill("SIGKILL"), 250_000);
      killTimer.unref();
    };
    const cancel = () => stop(new Error("Image request cancelled"));
    signal?.addEventListener("abort", cancel, { once: true });
    const timeout = setTimeout(
      () => stop(new Error("PC image request timed out")),
      950_000,
    );
    child.stdin.on("error", () => {
      /* exit status carries the remote failure */
    });
    child.stdout.on("data", (data: Buffer) => {
      bytes += data.length;
      if (bytes > 12 * 1024 * 1024)
        stop(new Error("PC image response exceeds 12 MiB"));
      else if (!failure) chunks.push(data);
    });
    child.stderr.on("data", (data: Buffer) => {
      stderr = (stderr + data.toString()).slice(-2048);
    });
    child.on("error", (error) => {
      failure ??= error;
    });
    child.on("close", (code) => {
      clearTimeout(timeout);
      clearTimeout(killTimer);
      signal?.removeEventListener("abort", cancel);
      if (failure || code !== 0) {
        reject(
          failure ??
            new Error(stderr.trim() || `PC image job exited with code ${code}`),
        );
        return;
      }
      const png = Buffer.concat(chunks);
      if (png.subarray(0, 8).toString("hex") !== "89504e470d0a1a0a")
        reject(new Error("PC returned no valid PNG"));
      else resolve(png);
    });
    child.stdin.write(request + "\n");
    if (signal?.aborted) cancel();
  });
}

type ChatSelection = { provider: string; id: string; baseUrl: string };

function needsPcImage(model?: ChatSelection) {
  if (model?.provider !== "strata" || !deployment.chatModels.includes(model.id))
    return false;
  try {
    const origin = new URL(model.baseUrl).origin;
    return (
      origin === deployment.endpoint ||
      (existsSync(executor) &&
        ["http://127.0.0.1:9931", "http://localhost:9931"].includes(origin))
    );
  } catch {
    return false;
  }
}

export default function (pi: ExtensionAPI) {
  const config: Parameters<ExtensionAPI["registerProvider"]>[1] = {
    name: "PC · Local Image",
    // Non-secret availability marker for Pi's legacy provider; SSH authenticates the request.
    apiKey: "ssh-transport",
    models: [
      {
        type: "image",
        id,
        name: "Qwen-Image 2.1 · PC local",
        api,
        baseUrl: deployment.endpoint,
        input: ["text", "image"],
        output: ["image"],
        cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
      },
    ],
    images: {
      [api]: {
        async generateImages(_model, context, options) {
          const result = { api, provider, model: id, timestamp: Date.now() };
          try {
            const prompt = context.input
              .flatMap((b) => (b.type === "text" ? [b.text] : []))
              .join("\n");
            const refs = context.input.filter((b) => b.type === "image");
            if (
              refs.length > 1 ||
              refs.some(
                (b) => !["image/png", "image/jpeg"].includes(b.mimeType),
              )
            ) {
              throw new Error("PC accepts one PNG or JPEG reference image");
            }
            if (options?.size && options.size !== "1K")
              throw new Error("PC supports only 1K image size");
            const shape = Object.hasOwn(
              dimensions,
              options?.aspectRatio ?? "1:1",
            )
              ? dimensions[options?.aspectRatio ?? "1:1"]
              : undefined;
            if (!shape)
              throw new Error("Unsupported aspect ratio for PC Qwen-Image");
            const [width, height] = shape;
            const request = JSON.stringify({
              prompt,
              width,
              height,
              reference: refs[0]?.data,
            });
            if (Buffer.byteLength(request) >= 16 * 1024 * 1024)
              throw new Error("Image request is too large");
            const png = await runJob(request, options?.signal);
            return {
              ...result,
              stopReason: "stop",
              output: [
                {
                  type: "image",
                  mimeType: "image/png",
                  data: png.toString("base64"),
                },
              ],
            };
          } catch (error) {
            return {
              ...result,
              stopReason: options?.signal?.aborted ? "aborted" : "error",
              output: [],
              errorMessage:
                error instanceof Error ? error.message : String(error),
            };
          }
        },
      },
    },
  };
  let registered = false;
  function update(model?: ChatSelection) {
    const needed = needsPcImage(model);
    if (needed === registered) return;
    if (needed) pi.registerProvider(provider, config);
    else pi.unregisterProvider(provider);
    registered = needed;
  }
  pi.on("session_start", (_event, ctx) => update(ctx.model));
  pi.on("model_select", (event) => update(event.model));
  pi.on("session_shutdown", () => update());

  pi.on("before_agent_start", (event, ctx) => {
    update(ctx.model);
    const { selectedTools, hiddenTools, sections } = event.systemPromptOptions;
    // Observe Pi's loadout without overriding its settings or MCP discovery.
    if (
      !registered ||
      !selectedTools.includes("codemode") ||
      hiddenTools.includes("codemode") ||
      !pi
        .getAllTools()
        .some(
          (tool) =>
            tool.name === "codemode" &&
            tool.sourceInfo.path === "builtin:codemode",
        )
    ) {
      delete sections["pc-image"];
      return;
    }
    sections["pc-image"] =
      "When explicitly asked to create or edit an image, prefer the local Pi image model pc-image/qwen-image-2.1 via codemode models.generateImages. Attach its output with image(block). Allow up to 950 seconds (or omit the script deadline). The backend handles GPU handoff; do not run shell commands to unload or load models. If local generation fails, report the failure instead of silently sending the prompt to a cloud image model.";
  });
}
