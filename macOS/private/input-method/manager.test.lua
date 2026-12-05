-- Hammerspoon API-shape/lifecycle smoke test; real GUI tests are separate.
local queue, requests = {}, {}
local source, bundle = 'com.apple.keylayout.ABC', 'com.github.wez.wezterm'
local want = 'im.rime.inputmethod.Squirrel.Hans'
local tick
local windowTitle = 'tmux:/tmp/default:/dev/ttys001'
local focusReads = 0
local now, rexReply, rexPane = 1000, 0, 'block:a1'
local systemAX, appAX = nil, nil
local rexFocusEvent, observerStopped
local rexEditing, rexReporter = true, 'local'
local function ax(kind)
  return {attributeValue=function() return kind and {
    pid=function() return 4242 end,
    attributeValue=function(_, name)
      if name == 'AXRole' then return kind == 'terminal' and 'AXTextArea' or 'AXButton' end
      if name == 'AXDescription' then return 'Terminal' end
    end,
  } end}
end
local function object()
  return setmetatable({}, {__index=function(_, name)
    return function(self) return self end
  end})
end
local function later(fn)
  local t = {stopped=false}
  function t:stop() self.stopped=true end
  queue[#queue+1]=function() if not t.stopped then fn() end end
  return t
end
local app = {bundleID=function() return bundle end, pid=function() return 4242 end}
package.preload['hs.ipc'] = function() return {} end
package.preload['ime_policy'] = function() return {
  ABC='com.apple.keylayout.ABC', RIME='im.rime.inputmethod.Squirrel.Hans', WEZTERM='com.github.wez.wezterm',
  GHOSTTY='com.mitchellh.ghostty', REX='com.superlogical.rex',
  isTerminal=function(b)
    return b=='com.github.wez.wezterm' or b=='com.mitchellh.ghostty' or b=='com.superlogical.rex'
  end,
  managed=function() return true end,
  desired=function(b, terminal)
    if b=='com.superlogical.rex' and terminal and (terminal.reporter=='editing'
        or (terminal.reporter=='local' and terminal.pane=='block:a1' and rexEditing)) then
      return 'im.rime.inputmethod.Squirrel.Hans', {pid=123}
    end
    if b=='com.mitchellh.ghostty' and windowTitle == 'direct Pi' then
      if not terminal then return nil end
      assert(terminal.native and terminal.pid==42 and terminal.tty=='/dev/ttys020')
    end
    if b=='com.github.wez.wezterm' or b=='com.mitchellh.ghostty' then return want, want:find('Squirrel') and {pid=123} or nil end
    return 'com.apple.keylayout.ABC'
  end,
} end
hs = {
  logger={new=function() return {w=function() end,i=function() end} end},
  settings={get=function() end,set=function() end},
  fs={dir=function() return function() end end},
  json={decode=function() return {} end},
  application={frontmostApplication=function() return app end, get=function() return app end,
    applicationForPID=function() return app end,
    watcher={activated=1,new=function() return object() end}},
  axuielement={systemWideElement=function() return ax(systemAX) end,
    applicationElement=function() return ax(appAX) end,
    observer={new=function(pid)
      assert(pid==4242)
      local observer=object()
      function observer:callback(fn) rexFocusEvent=fn;return self end
      function observer:addWatcher(_, event) assert(event=='AXFocusedUIElementChanged');return self end
      function observer:stop() observerStopped=true end
      return observer
    end}},
  window={focusedWindow=function() return {title=function() return windowTitle end, id=function() return 1 end,
    application=function() return app end} end,
    filter={new=function() return object() end}},
  pathwatcher={new=function() return object() end},
  accessibilityState=function() return true end,
  timer={secondsSinceEpoch=function() return now end,
    doAfter=function(_,fn) return later(fn) end,
    doEvery=function(_,fn) tick=fn;return object() end},
  keycodes={currentSourceID=function(value) if value then source=value;return true end; return source end,
    inputSourceChanged=function() end},
  task={new=function(path, callback, args, ...)
    if path=='@REX_FOCUS@' then
      local task=object()
      function task:start()
        later(function() callback(rexReply, rexPane .. ' ' .. rexReporter, '') end)
        return self
      end
      return task
    end
    if path=='/usr/bin/osascript' then
      assert(args[2]:find('set fieldSeparator to character id 9', 1, true),
        'Ghostty defines a tab class: use an explicit ASCII TAB, not bare tab')
      assert(not args[2]:find('& tab &', 1, true), 'application tab class is not a field separator')
      focusReads=focusReads+1
      local task=object()
      function task:start()
        later(function() callback(0, 'surface-1\t42\t/dev/ttys020\n', '') end)
        return self
      end
      return task
    end
    assert(select('#',...)==0, 'hs.task.new: args must be argument 3, not nil + argument 4')
    assert(type(args)=='table' and args[2]=='4242')
    requests[#requests+1]=args
    local task = object()
    function task:setEnvironment(env)
      assert(env.__CFBundleIdentifier==nil, 'do not inherit Hammerspoon Cocoa identity')
      return self
    end
    function task:start() later(function() source=args[1];callback(0,'','') end);return self end
    return task
  end},
}
local function drain()
  local count=0
  while #queue>0 do
    count=count+1;assert(count<30)
    table.remove(queue,1)()
  end
end
dofile(arg[1]);drain()
assert(#requests==1 and source==want)
assert(inputMethodManager.status().nativeExit==0)
for _=1,10 do tick();drain() end
assert(#requests==1, 'stable editor must not respawn selectors')
want='com.apple.keylayout.ABC';tick();drain()
assert(#requests==2 and source==want, 'ordinary tab uses focused-app ABC request')
want='im.rime.inputmethod.Squirrel.Hans';tick();drain()
assert(#requests==3 and source==want, 'returning to Pi reactivates actual IME')
bundle='org.gnu.Emacs';tick();drain()
assert(#requests==3 and source=='com.apple.keylayout.ABC', 'preserve existing Emacs rule')
bundle='com.mitchellh.ghostty';tick();drain()
assert(#requests==4 and source==want, 'Ghostty uses the focused terminal actuator')
for _=1,10 do tick();drain() end
assert(#requests==4, 'stable Ghostty editor must not respawn selectors')
windowTitle='direct Pi';want='com.apple.keylayout.ABC';tick();drain()
assert(focusReads==1 and #requests==5 and source==want, 'native focus query resolves direct shell')
want='im.rime.inputmethod.Squirrel.Hans';tick();drain()
assert(#requests==6 and source==want, 'direct Pi editor can activate Chinese')
local function advance(delta)
  now = now + delta; tick(); drain()
end
bundle='com.superlogical.rex'; systemAX='terminal'; appAX='terminal'; advance(0.4)
assert(source==want)
local rexRequests = #requests
rexEditing=false; advance(0.2)
assert(source==want and #requests==rexRequests, 'same-pane editor gap must not interrupt preedit')
rexEditing=true; advance(0.2)
systemAX=nil; advance(0.4)
assert(source==want and #requests==rexRequests, 'app-local AX retains terminal focus under candidate UI')
appAX=nil; advance(0.2); advance(0.2)
assert(source==want and #requests==rexRequests, 'brief missing AX must not switch to ABC')
appAX='terminal'; rexReply=1; advance(0.4)
assert(source==want and #requests==rexRequests, 'one failed query must not clear Rex focus')
rexReply=0; rexPane='block:b2'; advance(0.4)
assert(source=='com.apple.keylayout.ABC' and #requests==rexRequests+1, 'confirmed shell pane switches immediately')
rexPane='block:a1'; rexFocusEvent(); drain()
assert(source==want and #requests==rexRequests+2, 'focus event queries without waiting for the poll')
systemAX='button'; advance(0.2)
assert(source==want and #requests==rexRequests+2, 'brief nonterminal AX must not interrupt preedit')
systemAX='terminal'; advance(0.2)
assert(source==want and #requests==rexRequests+2)
systemAX='button'; advance(0.2); advance(0.9)
assert(source=='com.apple.keylayout.ABC' and #requests==rexRequests+3, 'sustained Rex UI focus uses ABC')
systemAX='terminal'; advance(0.4)
assert(source==want and #requests==rexRequests+4)
rexReply=1; advance(0.4); advance(1.4)
assert(source==want, 'a short stale snapshot must not cancel preedit')
advance(0.9); advance(3)
assert(source==want and #requests==rexRequests+4,
  'expired Rex focus leaves IME alone until the destination is known')
rexReply=0; rexPane='block:b2'; rexFocusEvent(); drain()
assert(source=='com.apple.keylayout.ABC' and #requests==rexRequests+5,
  'confirmed shell still switches after a long interruption')
rexReporter='editing'; advance(0.4)
assert(source==want, 'remote editing state changes even if the pane stays the same')
rexReporter='abc'; advance(0.4); advance(0.9)
assert(source=='com.apple.keylayout.ABC', 'remote editor exit returns the pane to ABC')
source=want; advance(0.2)
assert(source=='com.apple.keylayout.ABC', 'remote shell enforces ABC after manual source change')
rexPane='block:a1'; rexReporter='local'; rexFocusEvent(); drain()
assert(source==want, 'local Pi activates Chinese before exiting')
rexReporter='shell'; advance(0.4)
assert(source=='com.apple.keylayout.ABC', 'same-pane foreground shell supersedes the old editing lease immediately')
source=want; advance(0.2)
assert(source=='com.apple.keylayout.ABC', 'same shell pane continues to enforce ABC')
inputMethodManager.stop()
assert(observerStopped, 'Rex AX observer must stop on reload')
print('Hammerspoon actuator/native Ghostty API/Rex focus handoff: PASS')
