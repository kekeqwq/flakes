lib:
# Home Manager can update Pi before the PC router. Keep the same budget for
# both catalogs so the first turn after a handoff can compact in time.
lib.genAttrs
  (map (id: "strata/${id}") (
    lib.attrValues (lib.importJSON ./pi-pc-models.json)
    ++ [
      "qwen4-titan"
      "qwen4-atomic"
    ]
  ))
  (_: {
    reserveTokens = 32768;
    keepRecentTokens = 12288;
  })
