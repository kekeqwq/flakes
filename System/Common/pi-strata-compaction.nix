lib:
# Home Manager can update Pi before the PC router. Keep the same budget for
# prior IDs so the first turn after a handoff can compact in time.
lib.genAttrs
  (map (id: "strata/${id}") (
    lib.attrValues (lib.importJSON ./pi-pc-models.json)
    ++ lib.importJSON ./pi-pc-legacy.json
    ++ [ "AtomicChat/Muse-Glimmer-1.5-30B" ]
  ))
  (model: {
    # Start Muse's dense prefill earlier on a long cross-model handoff.
    reserveTokens =
      if model == "strata/${(lib.importJSON ./pi-pc-models.json).muse}" then 49152 else 32768;
    keepRecentTokens = 12288;
  })
