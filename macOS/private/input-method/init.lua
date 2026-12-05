-- Nix-managed. Edit macOS/private/input-method/* in flakes, not this generated link.
require('hs.ipc')
local policy = require('ime_policy')
local log = hs.logger.new('input-method', 'info')
local root = os.getenv('HOME') .. '/.local/state/input-method'
local memories = hs.settings.get('input-method.memories') or {}
local active, generation = nil, 0
local schedule
local ghosttyFocus, ghosttyFocusTask, ghosttyFocusExit
local ghosttyFocusRequestedAt = 0
local rexFocus, rexTask, rexRequestAt, rexUnknownAt
local rexFocusReason, rexObserver, rexObserverPid, rexFocusEpoch
local rexChinese, rexDowngradeAt
local REX_POLL = 0.32
local REX_SNAPSHOT_MAX_AGE = 1.6
local REX_AX_GRACE = 0.45
local pending, verify
local nativeTask, nativeKey, nativeApplied, nativeExit
local nativeAttempts = 0
local actuator = '@INPUT_SOURCE_SELECT@'
local M = { events = {} }
local function note(kind, detail)
  table.insert(M.events, {time=hs.timer.secondsSinceEpoch(), kind=kind, detail=detail})
  if #M.events > 60 then table.remove(M.events, 1) end
end

local function readJSON(path)
  local file = io.open(path, 'r')
  if not file then return nil end
  local data = file:read(65536); file:close()
  local ok, value = pcall(hs.json.decode, data)
  if ok and type(value) == 'table' then return value end
end
local function records(directory, key)
  local result = {}
  for name in hs.fs.dir(directory) do
    if name:match('^[^%.].*%.json$') then
      local value = readJSON(directory .. '/' .. name)
      if value then
        if key then
          for _, entry in ipairs(value[key] or {}) do table.insert(result, entry) end
        else table.insert(result, value) end
      end
    end
  end
  return result
end
local function frontBundle()
  local app = hs.application.frontmostApplication()
  -- Tinycast is a nonactivating AXSystemDialog: macOS still reports WeChat
  -- as frontmost. Prefer the owner of the actual focused AX text field.
  local ok, pid = pcall(function()
    local element = hs.axuielement.systemWideElement():attributeValue('AXFocusedUIElement')
    return element and element:pid()
  end)
  local owner = ok and pid and hs.application.applicationForPID(pid)
  if not owner then
    local window = hs.window.focusedWindow()
    owner = window and window:application()
  end
  if owner and (owner:bundleID() or ''):find('tinycast', 1, true) then app = owner end
  return app and app:bundleID()
end
local function prefixHeld()
  local value = readJSON(root .. '/prefix.json')
  if not value or value.active ~= true then return false end
  -- A missed restore expires instead of pinning ABC indefinitely.
  return type(value.expires) == 'number' and hs.timer.secondsSinceEpoch() <= value.expires
end
local function rexTerminal()
  local app = hs.application.frontmostApplication()
  if not app or app:bundleID() ~= policy.REX then return nil end
  local win = hs.window.focusedWindow()
  if not win or win:application():pid() ~= app:pid() then return nil end
  local pid = app:pid()
  local function classify(element)
    if not element or element:pid() ~= pid then return 'unknown' end
    local role = element:attributeValue('AXRole')
    if not role then return 'unknown' end
    if role ~= 'AXTextArea' then return 'nonterminal' end
    local description = element:attributeValue('AXDescription')
    if not description then return 'unknown' end
    return description == 'Terminal' and 'terminal' or 'nonterminal'
  end
  local ok, kind = pcall(function()
    return classify(hs.axuielement.systemWideElement():attributeValue('AXFocusedUIElement'))
  end)
  if not ok or kind == 'unknown' then
    -- An input-method candidate window can temporarily own system-wide AX
    -- focus without taking the terminal focus inside the frontmost Rex app.
    ok, kind = pcall(function()
      return classify(hs.axuielement.applicationElement(app):attributeValue('AXFocusedUIElement'))
    end)
  end
  return win:id(), pid, ok and kind or 'unknown'
end
local function resetRexQuery()
  local running = rexTask
  rexTask, rexRequestAt = nil, nil
  rexFocusEpoch = (rexFocusEpoch or 0) + 1
  if running then running:terminate() end
end
local function clearRex()
  resetRexQuery()
  rexFocus, rexUnknownAt = nil, nil
end
local function watchRexFocus(bundle)
  local app = bundle == policy.REX and hs.application.frontmostApplication()
  local pid = app and app:pid()
  if rexObserverPid == pid then return end
  if rexObserver then rexObserver:stop() end
  rexObserver, rexObserverPid = nil, pid
  if not pid or not hs.axuielement.observer then return end
  -- Focus notifications remove the wait for the polling interval when
  -- switching tabs/splits. No global key/mouse taps or input buffering.
  local ok, observer = pcall(function()
    local watcher = hs.axuielement.observer.new(pid)
    watcher:callback(function()
      if rexObserver ~= watcher or frontBundle() ~= policy.REX then return end
      -- Invalidate the result of an in-flight query, but let it finish. AX
      -- bursts must not keep killing the subprocess before it can answer.
      rexFocusEpoch = (rexFocusEpoch or 0) + 1
      rexRequestAt = nil
      schedule()
    end)
    local element = hs.axuielement.applicationElement(app)
    watcher:addWatcher(element, 'AXFocusedUIElementChanged')
    watcher:start()
    return watcher
  end)
  if ok then rexObserver = observer end
end
local function rexRecord()
  local window, pid, kind = rexTerminal()
  if not window or kind == 'nonterminal' then
    rexFocusReason = kind or 'no-window'
    clearRex(); return nil
  end
  if rexFocus and (rexFocus.window ~= window or rexFocus.pid ~= pid) then clearRex() end
  local now = hs.timer.secondsSinceEpoch()
  if kind == 'unknown' then
    rexUnknownAt = rexUnknownAt or now
    rexFocusReason = 'ax-unavailable'
    if now - rexUnknownAt >= REX_AX_GRACE then clearRex(); return nil end
    return rexFocus and now - rexFocus.updated < REX_SNAPSHOT_MAX_AGE and rexFocus or nil
  end
  rexUnknownAt = nil
  if not rexTask and (not rexRequestAt or now - rexRequestAt >= REX_POLL) then
    rexRequestAt = now
    local epoch = rexFocusEpoch
    local task
    task = hs.task.new('@REX_FOCUS@', function(code, output)
      if rexTask ~= task then return end
      rexTask = nil
      if epoch ~= rexFocusEpoch then schedule(); return end
      local currentWindow, currentPid, currentKind = rexTerminal()
      if currentWindow ~= window or currentPid ~= pid or currentKind == 'nonterminal' then
        clearRex(); return
      end
      if code ~= 0 then
        -- Do not turn a transport/Automation failure into a shell report.
        -- The snapshot expires; the existing input source is left alone.
        rexFocusReason = 'query-failed'
        return
      end
      if currentKind ~= 'terminal' then return end
      local pane, reporter = output:match('^(block:[0-9a-f%-]+) (%a+)%s*$')
      if reporter ~= 'local' and reporter ~= 'editing' and reporter ~= 'abc' and reporter ~= 'shell' then
        rexFocusReason = 'no-focused-block'
        rexFocus = nil
        return
      end
      rexFocusReason = 'focused-block'
      local changed = not rexFocus or rexFocus.pane ~= pane or rexFocus.reporter ~= reporter
      rexFocus = {window=window, pid=pid, pane=pane, reporter=reporter, updated=hs.timer.secondsSinceEpoch()}
      if changed and schedule then schedule() end
    end, {})
    if task then
      task:setEnvironment({HOME=os.getenv('HOME'), USER=os.getenv('USER'),
        TMPDIR=os.getenv('TMPDIR'), PATH='/usr/bin:/bin:/usr/sbin:/sbin'})
    end
    rexTask = task
    if not task or not task:start() then rexTask = nil end
  end
  if rexFocus and now - rexFocus.updated < REX_SNAPSHOT_MAX_AGE then return rexFocus end
  if rexFocusReason == 'focused-block' then rexFocusReason = 'snapshot-expired' end
  return nil
end
local function terminalRecord(bundle)
  if policy.REX and bundle == policy.REX then return rexRecord() end
  -- WezTerm reports its pane over its own Lua hook; Ghostty has no scripting,
  -- so the window title (pushed by tmux set-titles) identifies its client.
  if bundle == policy.WEZTERM then
    return readJSON(root .. '/wezterm.json')
  end
  if bundle == policy.GHOSTTY then
    local win = hs.window.focusedWindow()
    if not win then return nil end
    local title = win:title() or ''
    -- tmux remains the fast path and needs no Automation permission.
    if title:match('^tmux:') or title:match('^pi%-ime:') or title:match('^ghostty%-shell:') then
      return {title=title, blocked=false}
    end
    local window, now = win:id(), hs.timer.secondsSinceEpoch()
    if not ghosttyFocusTask and now - ghosttyFocusRequestedAt >= 0.15 then
      ghosttyFocusRequestedAt = now
      local task
      task = hs.task.new('/usr/bin/osascript', function(code, output)
        if ghosttyFocusTask ~= task then return end
        ghosttyFocusTask = nil
        ghosttyFocusExit = code
        local focused = hs.window.focusedWindow()
        if code ~= 0 then
          -- Permission denied or app unavailable: do not flood prompts/retries.
          ghosttyFocusRequestedAt = hs.timer.secondsSinceEpoch() + 3
          ghosttyFocus = nil
          return
        end
        if frontBundle() ~= policy.GHOSTTY or not focused
            or focused:id() ~= window or focused:title() ~= title then return end
        local surface, pid, tty = output:match('^([^\t\r\n]+)\t(%d+)\t(/dev/[^\r\n]+)')
        if not surface or tonumber(pid) <= 0 then return end
        ghosttyFocus = {native=true, window=window, pane=surface, pid=tonumber(pid),
          tty=tty, sourceTitle=title, updated=hs.timer.secondsSinceEpoch()}
        if schedule then schedule() end
      end, {'-e', [[with timeout of 1 seconds
        set fieldSeparator to character id 9
        tell application id "com.mitchellh.ghostty"
          set t to focused terminal of selected tab of front window
          return (id of t) & fieldSeparator & ((pid of t) as text) & fieldSeparator & (tty of t)
        end tell
      end timeout]]})
      ghosttyFocusTask = task
      if not task or not task:start() then ghosttyFocusTask = nil end
    end
    if ghosttyFocus and ghosttyFocus.window == window and ghosttyFocus.sourceTitle == title
        and now - ghosttyFocus.updated < 0.6 then return ghosttyFocus end
    return nil
  end
  return nil
end
local function desired()
  local bundle = frontBundle()
  if not bundle then return nil end
  if policy.REX and bundle == policy.REX then
    local terminal = rexRecord()
    -- Pi can exit without moving focus. The confirmed foreground shell
    -- supersedes Pi's old lease and the same-pane composition grace period.
    if terminal and terminal.reporter == 'shell' then
      if rexChinese then note('rex-abc', 'foreground-shell') end
      rexChinese, rexDowngradeAt = nil, nil
      return policy.ABC
    end
    local now = hs.timer.secondsSinceEpoch()
    local want, context = policy.desired(bundle, terminal, {}, records(root .. '/pi'), now, memories, false)
    local pane = terminal and terminal.pane
    if want == policy.RIME then
      rexChinese, rexDowngradeAt = {pane=pane, window=terminal.window, context=context}, nil
    elseif rexChinese then
      local window = hs.window.focusedWindow()
      local sameWindow = not window or window:id() == rexChinese.window
      -- Missing metadata is not evidence that the user left Pi. Keep the
      -- current source without issuing any selector request. Polling and the
      -- AX watcher still resolve the next real tab/pane change.
      if not pane and sameWindow and rexFocusReason ~= 'nonterminal' then
        rexDowngradeAt = nil
        return nil
      end
      -- A different confirmed pane/window is immediate. On the same pane,
      -- absorb short editor/AX gaps rather than cancelling CJK preedit.
      if (not pane or pane == rexChinese.pane) and sameWindow then
        rexDowngradeAt = rexDowngradeAt or now
        if now - rexDowngradeAt < 0.8 then return policy.RIME, rexChinese.context end
      end
      note('rex-abc', pane and 'pi-not-editing-or-different-pane' or (rexFocusReason or 'unresolved'))
      rexChinese, rexDowngradeAt = nil, nil
    end
    if not pane and rexFocusReason ~= 'nonterminal' then return nil end
    return want, context
  end
  return policy.desired(bundle, terminalRecord(bundle),
                        records(root .. '/tmux', 'clients'), records(root .. '/pi'),
                        hs.timer.secondsSinceEpoch(), memories, prefixHeld())
end
local function cancel(timer) if timer then timer:stop() end end

local function cancelNative()
  local task = nativeTask
  nativeTask = nil
  if task then note('cancel', nativeKey); task:terminate() end
end
local function selectTerminal(want, context, bundle)
  local terminal = terminalRecord(bundle) or {}
  local key = bundle .. ':' .. want .. ':' .. tostring(context and context.pid)
    .. ':' .. tostring(terminal.window) .. ':' .. tostring(terminal.pane) .. ':' .. tostring(terminal.title)
  if nativeKey ~= key then
    cancelNative(); nativeKey = key; nativeApplied = nil; nativeAttempts = 0
  end
  if bundle == policy.REX and not nativeTask and hs.keycodes.currentSourceID() == want then
    nativeApplied = key
    return
  end
  if nativeTask or (nativeApplied == key and hs.keycodes.currentSourceID() == want)
      or nativeAttempts >= 3 then return end
  local app = hs.application.get(bundle or policy.WEZTERM)
  if not app then return end
  nativeAttempts = nativeAttempts + 1
  note('request', key)
  local task
  task = hs.task.new(actuator, function(code, _, stderr)
    if nativeTask ~= task then return end
    nativeTask = nil
    nativeExit = code
    note('complete', tostring(code) .. ':' .. key)
    if code == 0 then nativeApplied = key; nativeAttempts = 0
    elseif code ~= 75 then log.w('Focused-app IME selection failed: ' .. tostring(code) .. ' ' .. stderr) end
  end, {want, tostring(app:pid())})
  if task then
    task:setEnvironment({HOME=os.getenv('HOME'), USER=os.getenv('USER'),
      TMPDIR=os.getenv('TMPDIR'), PATH='/usr/bin:/bin:/usr/sbin:/sbin'})
  end
  nativeTask = task
  if not task or not task:start() then nativeTask = nil; log.w('Cannot launch focused-app IME selector') end
end

local function apply(attempt)
  attempt = attempt or 0
  local bundle = frontBundle()
  if not bundle then return end
  if bundle ~= active then
    clearRex()
    rexChinese, rexDowngradeAt = nil, nil
    note('app', bundle)
    active = bundle
    generation = generation + 1
    if not policy.managed(bundle) and not memories[bundle] then
      memories[bundle] = hs.keycodes.currentSourceID()
      hs.settings.set('input-method.memories', memories)
    end
  end
  watchRexFocus(bundle)
  local want, context = desired()
  if policy.isTerminal(bundle) and want then
    selectTerminal(want, context, bundle)
    return
  end
  cancelNative(); nativeKey = nil; nativeApplied = nil; nativeAttempts = 0
  if not want then return end
  local token = generation
  if hs.keycodes.currentSourceID() ~= want then
    note('TIS', bundle .. ':' .. want)
    if not hs.keycodes.currentSourceID(want) then
      log.w('Cannot select input source ' .. want)
    end
    cancel(verify)
    if attempt < 2 then
      verify = hs.timer.doAfter(0.15, function()
        if generation == token and frontBundle() == bundle then apply(attempt + 1) end
      end)
    end
  end
end
schedule = function()
  generation = generation + 1
  cancel(pending)
  cancel(verify)
  pending = hs.timer.doAfter(0.02, function() apply() end)
end

M.appWatcher = hs.application.watcher.new(function(_, event)
  if event == hs.application.watcher.activated then schedule() end
end):start()
M.windowWatcher = hs.window.filter.new(true):setDefaultFilter({allowRoles='*'}):subscribe({
  hs.window.filter.windowFocused, hs.window.filter.windowUnfocused,
  hs.window.filter.windowVisible, hs.window.filter.windowNotVisible,
  hs.window.filter.windowDestroyed,
}, schedule)
M.fileWatcher = hs.pathwatcher.new(root, schedule):start()
-- Expire a crashed Pi's lease; stable policy does not cause any IME switches.
M.leaseTimer = hs.timer.doEvery(0.2, function()
  local bundle = frontBundle()
  -- Also detect nonactivating panels closing; no application activation is
  -- emitted then. An unchanged app/policy never makes a native source switch.
  if bundle ~= active or policy.isTerminal(bundle) then apply() end
end)
hs.keycodes.inputSourceChanged(function()
  local bundle = frontBundle()
  note('source', tostring(bundle) .. ':' .. tostring(hs.keycodes.currentSourceID()))
  if bundle and bundle == active and not policy.managed(bundle) then
    memories[bundle] = hs.keycodes.currentSourceID()
    hs.settings.set('input-method.memories', memories)
  end
  if bundle and policy.managed(bundle) then schedule() end
end)
-- Native Squirrel sessions enforce Chinese via pi_chinese_lock.lua.
-- No synthetic keystrokes: WezTerm may consume control/function keys before IME.

function M.status()
  local want, context = desired()
  return { front = frontBundle(), source = hs.keycodes.currentSourceID(),
           desired = want, pi = context and context.pid, trusted = hs.accessibilityState(),
           nativePending = nativeTask ~= nil, nativeContext = nativeApplied,
           nativeExit = nativeExit, nativeAttempts = nativeAttempts,
           ghosttyFocusExit = ghosttyFocusExit, ghosttyFocusPending = ghosttyFocusTask ~= nil,
           rexFocusReason = rexFocusReason }
end
function M.stop()
  cancel(pending); cancel(verify); cancelNative(); clearRex(); watchRexFocus(nil)
  if ghosttyFocusTask then ghosttyFocusTask:terminate(); ghosttyFocusTask = nil end
  M.appWatcher:stop(); M.windowWatcher:unsubscribeAll(); M.fileWatcher:stop()
  M.leaseTimer:stop()
  hs.keycodes.inputSourceChanged(nil)
end
_G.inputMethodManager = M
hs.shutdownCallback = M.stop
schedule()
log.i('Input method manager loaded; macOS Accessibility permission is required.')
