# Tests read the checkout's model IDs. Installed helpers (including root's
# isolated -I process) read the same allowlist from an immutable store path.
script:
builtins.replaceStrings
  [ "../../System/Common/pi-pc-models.json" ]
  [ "${../../System/Common/pi-pc-models.json}" ]
  (builtins.readFile script)
