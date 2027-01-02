lib:
# Home Manager can update Pi before the PC router. Keep the same budget for
# prior IDs so the first turn after a handoff can compact in time.
let
  ids = lib.importJSON ./pi-pc-models.json;
  budgets =
    reserveTokens: models:
    lib.genAttrs (map (id: "strata/${id}") models) (_: {
      inherit reserveTokens;
      keepRecentTokens = 12288;
    });
in
budgets 32768 ([ ids.titan ] ++ lib.importJSON ./pi-pc-legacy.json)
# Start Muse's dense prefill earlier on a long cross-model handoff.
// budgets 49152 [
  ids.muse
  "HauhauCS/Muse-Glimmer-1.5-30B-Uncensored-HauhauCS-Aggressive"
  "nokeepai/Muse-Glimmer-1.5-30B-Unbound"
]
