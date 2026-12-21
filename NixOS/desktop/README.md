# Shared NixOS desktop / Niri / Catppuccin Mocha

## Host boundaries

`flake.nix` provides the common NixOS base (`nixosModules.default`),
including Home Manager, the shared packages/overlays and the optional desktop.
Every host imports that base; `my.desktop.enable = true` enables the complete
Linux desktop for user **keke**. The hostname is always host-specific.
The desktop is disabled by default. `NixOS/server/` always imports
`System/Common/` for the terminal environment. The desktop switch also enables
`System/Common/desktop/` for shared graphical applications. macOS imports
`macOS/private/`, which imports Common and enables that same shared desktop
layer, without importing Linux modules. See `AGENTS.md` for mandatory boundaries.

The desktop includes Niri, the application/package lists, themes, fonts,
input methods, Emacs, Ghostty, Waybar, wallpaper, audio, Steam,
NetworkManager, Bluetooth, removable-disk support and firmware updates.
Ordinary hosts use greetd to start `niri-session` for keke, with no user
login prompt. A host that sets `my.luks.enable` asks for the disk passphrase
before that. Deck disables greetd and uses Jovian's Steam/Niri session selector.

The selected Niri package retains the upstream compositor binary and session
lifecycle, but patches `niri-session` to pass explicit exported variable names
to `systemctl --user import-environment`. This removes systemd 262's deprecated
bare-import warning without dropping login/IME variables or suppressing stderr.
`checks.x86_64-linux.niri-session` exercises the real launcher with a fake user
manager/DBus command, including multiline environment values; it starts no real
session. The change takes effect through a system update on subsequent login,
not by restarting an existing compositor.

In fish (including SSH as the desktop user), `niri msg outputs` and other
`niri msg` commands automatically use the sole Niri socket in the user's runtime
directory when `NIRI_SOCKET` is unset. With multiple sessions, set `NIRI_SOCKET`
explicitly to choose one. The lookup runs per command, so reconnecting SSH is
not required when Niri restarts.

`hosts/deck/` owns Jovian, Deck hardware/kernel/storage, hostname/host ID,
resource limits, power-button behavior, display profiles, KMS/VA-API capture,
and its private LAN services. Nothing in `NixOS/desktop/` imports Deck files or
selects behavior by hostname. The retired `hosts/pc/` has been removed; it can
be recovered from Git history if its old hardware details are ever needed.

New Linux desktop instances import `NixOS/desktop/baseline.nix` (desktop enabled,
newest stable kernel). For a future host, add a
`mkNixos { modules = [ ./hosts/new-host ]; }` entry in `flake.nix`. Its module enables `my.desktop.enable = true` and supplies
only its own hostname, generated hardware/storage configuration, any GPU or
login overrides, and `system.stateVersion`. Optional display profiles go in
`my.desktop.niri.outputs = builtins.readFile ./outputs.kdl`. Provision the
user's password/SSH credentials separately; do not commit secrets. No VM or
`mynewvpc` host has been created yet.

## Boot and shutdown

Desktop Plymouth retains the boot splash for the compositor and starts its
shutdown splash after the user sessions and logind have stopped. Late kernel
console output goes to a background VT rather than over the splash; kernel
logging remains enabled. This is not a guarantee against a black interval while
firmware or the display driver changes modes. No splash delay is added.

The common NixOS systemd-boot configuration uses `console-mode auto`. The loader
uses the GOP resolution and firmware text modes to pick a suitable console mode;
it does not scale glyphs independently, and some firmware offers no better mode.
A console mode selected manually in the boot menu can override this setting.
Stock systemd-boot does not draw the Plymouth wallpaper in its menu.

Deferred: evaluate rEFInd or GRUB for a graphical HiDPI menu with larger text
and an optional shared wallpaper. Keep systemd-boot until the alternative can
boot the existing ARM64 Denali UKIs and preserve NixOS generation rollback.
Test it alongside the current loader before changing the default.

## Random wallpaper

One PNG snapshot at `/var/lib/keke-plymouth/wallpaper.png` is shared by Niri,
the next lock and Plymouth shutdown. With systemd-boot the same image is packed
into `keke-wallpaper.cpio` on the boot partition, so early Plymouth shows it
before the real root exists. The boot install hook only seeds that archive when
it is missing; other boot loaders fall back to the bundled default.

A fresh install starts in **default mode** with the repository wallpaper.
`nixos-rebuild switch` never rotates: it only seeds that default when the image
is absent, and otherwise leaves the image and mode untouched.

The control center owns the three transitions, each authorized by sudo inside
the dropdown (the existing PAM security-key cue, or a masked password prompt
when sudo falls back to one):

- **Random Switch** — pick a usable file from `~/Downloads/Wallpapers`, avoiding
  the current image when there is an alternative.
- **Default Wallpaper** — return to the repository image without scanning home.
- **Delete Wallpaper** — confirm, switch to a different image (or the default
  if none remains), then permanently remove the previous source file. The
  button is disabled for the default and for old snapshots with no source record.

`/var/lib/keke-plymouth/current-source` records the active file's basename and
identity. The helper checks this record against the current snapshot, and
removes the source as the desktop user only after rechecking its identity.
Symlinks and changed files are not deleted. An already displayed lock is
never restarted, user images never enter Git or the Nix store, and no history
of previously selected images is kept.

## Linux ARM64 package policy

The shared desktop also evaluates on `aarch64-linux`. Keep SpotX, Discord,
Snipaste, VIA and Steam out of its closure rather than allowing unsupported
packages globally. ECA uses the pinned official ARM64 Linux archive; its
interpreter and zlib dependency are resolved through Nix.

On an ARM64 Linux builder, run `nix build .#checks.aarch64-linux.package-boundaries --no-link`.
It evaluates the full desktop and a separate headless fixture, checks the
architecture exclusions, and runs `eca --version`. It does not activate a host
or replace hardware and desktop-session acceptance.

## Reproducibility audit (not yet complete)

A successful Nix build does **not** yet mean the whole current home directory
can be reproduced on a fresh host. The following still need separate work:

- Shared fonts are declared in `System/Common/desktop/fonts.nix`. MonoLisa Nasy
  normal/italic are user-supplied files under `pkgs/monolisa-nasy/`; confirm
  redistribution rights before publishing these proprietary files or caches.
  Linux defaults are MonoLisa for Latin and 仓耳今楷05 (TsangerJinKai05) for
  simplified/traditional Chinese, including monospace fallback. The latter is
  hash-pinned through chinese-fonts-overlay; unmodified W03/W05 vendor assets are
  personal/non-commercial and must not be redistributed via public caches.
  The legacy LXGW/WenKai package, user font files and helper definitions were
  removed entirely on the owner's request.
  No Japanese font policy is requested. All previously manual user fonts
  (Source Han Serif SC, PingFang, Hiragino, 今楷01 and duplicates) were
  removed on the owner's request; user font dirs keep only managed copies.
- Ghostty replaces WezTerm and its bar plugin. Shared fonts, Fish and themes
  are declared in Common; native macOS glass stays private. See
  `System/Common/desktop/TERMINALS.md` for remaining interactive acceptance tests.
  External Emacs dotfiles/Elpaca remain independently user-managed.
- Deck's homepage is tracked at `hosts/deck/center/index.html` and served from
  Nix store; `/kk/center` is no longer an installation prerequisite. Sunshine
  client state/certificates remain private instance data, not public store data.
- OpenList installation/service belong only to `hosts/deck/openlist.nix`.
  Its existing `/home/keke/data` configuration/database and per-disk mounts are
  private instance state, not part of the generic server or desktop. The
  disabled sing-box service also refers to external configuration.
- Fcitx5's static profile, toggle key (Ctrl+Shift+Space), Catppuccin candidate
  theme and Rime-Ice 小鹤双拼 selection are declared in `input-method.nix`.
  Each instance trains its own userdb; build caches can be regenerated. Neither
  userdb nor installation/user state is copied into Git or Nix store.
- Yazi uses qimgv for images and mpv for videos. Use `O` → LocalSend, or `g s`,
  to send selected local files of any type. qimgv's own saved GUI preferences
  are not managed. Chrome is the declared browser; extensions are restored by
  the user's Google account, not copied from an existing Chrome profile.
- Fastfetch's configuration and ASCII art are tracked in Common. Fish removes
  only recognized Fish 4.3 auto-migration files, keeping the declared defaults.
  The cursor is consistently Bibata-Modern-Ice, including Dconf.

The wallpaper, Niri base/display profiles, Rofi theme, GTK/Qt themes and Rime
configuration are already tracked or fetched with fixed hashes. Audit remaining
runtime dependencies before the VM test.

## Control Center

The rightmost Waybar NixOS icon opens the existing monitor-local popup system.
**Wallpaper** groups Default, Random, SFW Random, Choices Mode and source
removal. **Theme** groups Light, Dark and Auto. **System** groups lock,
restart, poweroff and any device actions. Hosts append argv-based actions via
`my.desktop.controlCenter.extraActions`; no hostname or Jovian dependency
exists in the shared UI. Deck adds `steamosctl switch-to-game-mode` under
System. Restart, poweroff and session switch require inline confirmation;
lock is immediate. Wallpaper mutations use the existing inline sudo flow.
The Choices Mode file picker passes a single local path as an argument,
not a shell command. Outside click and Escape dismiss the popup.

## Graphical boot

Plymouth is desktop-only and uses the same tracked mountain wallpaper as the
locker, with a Mocha overlay and lavender loading-ring/password UI. Early DRM
modules are hardware-private. Encryption is not enabled by desktop: the
instance owns its filesystem and disk-unlock policy. Firmware/modesetting
black frames cannot be promised away.

## Clipboard capture and idle lock

Snipaste is opt-in on x86_64 Linux (`my.desktop.snipaste.enable = true`) while the upstream AppImage download is unreliable. If enabled it starts with the graphical session. Niri captures native
Wayland regions/windows/screens directly to the clipboard without saving PNGs;
see `System/Common/desktop/SCREENSHOTS.md` for Pi/Telegram paste shortcuts and
macOS equivalents. Win+L locks immediately. The Niri-only idle timer is 300
seconds and respects keyboard/mouse activity and video playback inhibition in
windows as well as fullscreen. The lock screen shares the desktop wallpaper.
See `LOCK-SCREEN.md` and `tests/linux-idle-regression.py` for the real regression
procedure; fullscreen alone is deliberately not an idle exemption.

## Niri configuration

- `niri/config.kdl` is the main template. Home Manager installs a read-only store symlink at `~/.config/niri/config.kdl` and replaces older hand-edited copies.
- Displays are per instance: each host sets `my.desktop.niri.outputs` (for example, Deck reads `hosts/deck/outputs.kdl`). It is concatenated before `niri.extraConfig` and the shared template at build time: there are **no runtime includes**. The old `~/Downloads/deck.kdl` is no longer used and is left untouched as a backup.
- The AVerMedia capture card and PNP(LTM) LCD retain their EDID-specific profiles for optional use on Deck. The internal LCD uses `transform "normal"` and scale 1.5: the kernel's built-in 270° panel orientation already makes it landscape. Copying the effective transform reported by `niri msg outputs` back into the configuration would rotate it twice.
- The exact complete installed configuration is validated during the build and again before Home Manager activation. Invalid keybindings stop activation before files are replaced.
- Change permanent display settings in `hosts/deck/outputs.kdl` and rebuild. `switchscreen` only toggles eDP-1 at runtime through niri IPC; it never edits the managed configuration.
- Waybar and swaybg are started **only by user systemd services**. Do not additionally start them from niri, a shell, or XDG autostart. The default niri fallback configuration starts another Waybar if the main configuration cannot load.
- Icons use Papirus-Dark with the official Catppuccin Mocha/Mauve folder adaptation. Waybar explicitly overrides qBittorrent/Sunshine pixmaps with Papirus panel glyphs; Telegram keeps its dynamic attention/mute icons. Sunshine uses Papirus's screen-recording glyph because the theme has no dedicated Sunshine icon.
- Linux desktop chrome uses fixed Mocha (mauve accent); Ghostty follows native light/dark appearance using Latte/Mocha. Emacs remains in the shared external dotfiles checkout.
- `wallpapers/generate.py` regenerates the seeded 4K Mocha mountain wallpaper without third-party dependencies.

## Public configuration versus instance inputs

Partitioning/filesystem creation is manual at installation time. Each host owns
its disk layout, mounts and hardware identifiers; rebuild is not expected to
replicate another machine's partition table. Do not run destructive disk tools
as a reproducibility check.

Sunshine is entirely host-private. A desktop host does not install it, open
its ports, or proxy its web UI. Each host that wants streaming enables the
service and owns capture, GPU permissions, outputs, and any management proxy.
No capture defaults are copied from Deck into other hosts.

The optional server module configures qBittorrent Enhanced-nox when an instance
enables `services.qbittorrent`. Deck enables WebUI 8080 and its own download
directory `/var/lib/qBittorrent/downloads`. Public tracker URL policy is merged
without replacing private WebUI credentials. No old GUI torrent tasks/profile
are migrated. Set a private password during first deployment; use the HTTP UI
only on a trusted LAN or over SSH/TLS. Authentication protection remains on.
The service is independent of a graphical login.

Pi reproducibility covers installed plugins/dependencies, not account/model/
provider/failover state. Codex CLI and Zsh configuration are retired.

## Virtual Sunshine output

Surface and Deck opt in with `my.sunshine.virtual = true`. The Linux desktop
module loads the kernel's software-only VKMS driver (building just its module
against the selected kernel ABI if the kernel does not already provide it).
It does not replace the display GPU, inject EDID, change the internal panel
configuration, or require a USB-C dock or dummy plug. Niri requests a separate
1920×1080 at 60 Hz `Virtual-1` with scale 1, to the left of the physical layout.
Move a window/workspace there to stream it instead of mirroring the built-in
screen. On Surface, a successfully enabled virtual output counts as an
external output for Niri's lid logic; the sole-panel helper must not turn it off.

Sunshine starts in the **Niri desktop**, captures `Virtual-1` through Wayland
screencopy without a portal chooser or `CAP_SYS_ADMIN`, and does not fall back
to a physical output. Deck still uses VA-API encoding and retains Jovian's
existing login/game-mode selector. Enter Desktop Mode for this service;
this does not configure a virtual monitor for the separate Gamescope session.

After pulling and switching locally, start a fresh Niri session if the old
compositor is still running. In its terminal, check:

```sh
systemctl status sunshine-virtual-display.service --no-pager
niri msg outputs
systemctl --user status sunshine.service --no-pager
```

Look for a live `Virtual-1` at 1920×1080 and the ordinary eDP output. Verify in
Moonlight that an application placed on `Virtual-1` appears and input works.
Check lock and local input as separate steps. Configuration evaluation cannot
prove that the graphics driver imports the VKMS buffers or that frames reach
Moonlight. To revert, select the previous system generation or turn off
`my.sunshine.virtual` and set the desired physical capture policy explicitly;
a VKMS module already loaded is not force-unloaded during a switch.

## Sunshine on Deck

- No change to pairing, audio policy, VA-API device, or controller policy.
- Moonlight device pairing and portal screen consent are independent. The official client requires a pinned server certificate, so disabling pairing only on Sunshine is insufficient.
- Trusted clients remain in the private `~/.config/sunshine/sunshine_state.json`; certificates and keys must never be committed to Nix/Git. Exactly one enabled record per client certificate is required by the pinned Sunshine version.
- On the Mac, Moonlight defaults to relative/captured mouse mode. Its historical preference key is `mouseacceleration` (false); this key actually controls absolute remote-desktop mouse mode. Use Ctrl+Option+Shift+Z to release captured input, and click in the stream to capture again.
- LAN Web UI access is allowed; UPnP is disabled. Device trust is provisioned separately, not disabled. Additional clients must be provisioned once before they can connect.
- Deck's tracked homepage links to `http://<deck-host>:8282/`, nginx's proxy to
  `https://127.0.0.1:47990/`. This allows remote initialization/login/PIN pairing
  without a local browser. Authentication remains enabled (an unauthenticated
  configured instance returns HTTP 401). The LAN-facing proxy uses HTTP:
  do not expose it on the public Internet; use an SSH tunnel on untrusted
  networks. Enabling the desktop does not enable Sunshine. Only a host that
  explicitly enables it, and has a usable capture target, can stream.

## Deck deployment

```sh
cd ~/Repos/flakes
nix eval .#nixosConfigurations.deck.config.warnings --json
nix build .#checks.x86_64-linux.desktop-boundaries --no-link
sudo nixos-rebuild build --flake .#deck --max-jobs 2 --cores 4
# Only activate after reviewing the successful build:
sudo nixos-rebuild switch --flake .#deck --max-jobs 2 --cores 4
niri validate -c ~/.config/niri/config.kdl
systemctl status home-manager-keke.service
systemctl --user status waybar.service wallpaper.service
niri msg outputs
```

Both system and user failed-unit lists should be empty. Check that exactly one Waybar process exists (it may draw one bar on each active output).

Nix evaluation warnings are distinct from upstream compiler/initrd messages: the pinned kernel advertises firmware for GPUs other than the Deck, and systemd's optional dlopen-library scanner can report unavailable alternative SONAMEs. These messages are not suppressed by this configuration.
