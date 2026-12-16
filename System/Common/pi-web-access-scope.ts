import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { getProviderKind } from "./api.ts";
import access from "./access/dist/index.js";

export const accessTools = [
  "access_search",
  "access_fetch",
  "access_sources",
  "access_content",
];

export function installScopedAccess(pi: ExtensionAPI) {
  // Use the upstream handlers and schemas, but not its optional commands or
  // model-driven tool activation. The shared native tool manager owns scope.
  const scoped = Object.create(pi) as ExtensionAPI;
  scoped.registerCommand = () => {};
  scoped.registerTool = (definition) => {
    if (!accessTools.includes(definition.name)) return;
    const execute = definition.execute;
    pi.registerTool({
      ...definition,
      execute: async (id, params, signal, update, ctx) => {
        if (!ctx.model || getProviderKind(ctx.model) !== "unsupported") {
          return {
            content: [
              {
                type: "text",
                text: "Web Access is disabled for this model; use native web_search.",
              },
            ],
          };
        }
        // Search-provider results are allowed, but no separate curator or
        // auto-summary model calls. Fetch modes are limited in web-access.json.
        return execute(
          id,
          definition.name === "access_search"
            ? { ...params, workflow: "none" }
            : params,
          signal,
          update,
          ctx,
        );
      },
    });
  };
  access(scoped);
}
