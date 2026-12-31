import { homedir } from "node:os";
import { isAbsolute, relative, sep } from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { truncateToWidth, visibleWidth } from "@earendil-works/pi-tui";

// An optional inline status published only by the Codex quota extension.
const quotaStatus = "chatgpt-quota-inline";

function footerPath(cwd: string) {
  const fromHome = relative(homedir(), cwd);
  if (!fromHome) return "~";
  if (
    fromHome === ".." ||
    fromHome.startsWith(`..${sep}`) ||
    isAbsolute(fromHome)
  )
    return cwd;
  return `~${sep}${fromHome}`;
}

export default function (pi: ExtensionAPI) {
  pi.on("session_start", (_event, ctx) => {
    if (ctx.mode !== "tui") return;
    ctx.ui.setFooter((tui, theme, data) => ({
      dispose: data.onBranchChange(() => tui.requestRender()),
      invalidate() {},
      render(width) {
        const model = ctx.model;
        const branch = data.getGitBranch();
        const session = pi.getSessionName();
        const cwd = footerPath(ctx.cwd);
        const path = `${cwd}${branch ? ` (${branch})` : ""}${session ? ` • ${session}` : ""}`;
        const usage = ctx.getContextUsage();
        const size = usage?.contextWindow ?? model?.contextWindow;
        const capacity =
          size === undefined
            ? "—"
            : size >= 1000
              ? `${Math.round(size / 1000)}k`
              : String(size);
        const used =
          usage?.percent === null
            ? "?"
            : `${(usage?.percent ?? 0).toFixed(1)}%`;
        const statuses = data.getExtensionStatuses();
        const quota = statuses.get(quotaStatus);
        const left = `${quota ? `${quota} · ` : ""}${used}/${capacity}`;
        const available = width - visibleWidth(left) - 2;
        let right = "";
        if (model && available > 0) {
          const speed = statuses.get("astra-speed");
          const modelText = `${model.id}${model.reasoning ? ` • ${pi.getThinkingLevel()}` : ""}${speed ? ` • ${speed}` : ""}`;
          const full = `(${model.provider}) ${modelText}`;
          right =
            visibleWidth(full) <= available
              ? full
              : truncateToWidth(modelText, available);
        }
        const line = right
          ? left +
            " ".repeat(width - visibleWidth(left) - visibleWidth(right)) +
            right
          : left;
        const lines = [path, line].map((text) =>
          theme.fg("dim", truncateToWidth(text, width)),
        );
        const otherStatuses = [...statuses.entries()]
          .filter(([key]) => key !== quotaStatus && key !== "astra-speed")
          .sort(([a], [b]) => a.localeCompare(b))
          .map(([, text]) => text.replace(/[\r\n\t]/g, " ").trim())
          .join(" ");
        if (otherStatuses) lines.push(truncateToWidth(otherStatuses, width));
        return lines;
      },
    }));
  });
}
