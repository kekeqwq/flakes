lib:
# Home Manager can update Pi before the PC router. Keep the same budget for
# prior IDs so the first turn after a handoff can compact in time.
lib.genAttrs
  (map (id: "strata/${id}") (
    lib.attrValues (lib.importJSON ./pi-pc-models.json) ++ lib.importJSON ./pi-pc-legacy.json
  ))
  (_: {
    reserveTokens = 32768;
    keepRecentTokens = 12288;
  })
