{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.my.sunshine;
  webPort = toString (config.services.sunshine.settings.port + 1);
  virtualOutput = "Virtual-1";
  virtualReady = pkgs.writeShellScript "sunshine-virtual-ready" ''
    for attempt in {1..10}; do
      if ${pkgs.coreutils}/bin/timeout 2 ${config.programs.niri.package}/bin/niri msg --json outputs 2>/dev/null \
        | ${lib.getExe pkgs.jq} -e --arg name ${lib.escapeShellArg virtualOutput} \
          '.[$name] | (.name == $name and .current_mode != null and (.logical | type) == "object")' >/dev/null; then
        exit 0
      fi
      ${pkgs.coreutils}/bin/sleep 0.5
    done
    echo 'Sunshine: Niri has no active Virtual-1; refusing to capture another display.' >&2
    exit 1
  '';
in
{
  options.my.sunshine = {
    enable = lib.mkEnableOption "Sunshine on this host";
    virtual = lib.mkEnableOption ''
      a 1920×1080 VKMS output in the Niri desktop, captured exclusively via Wayland
    '';
    capture = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      example = "DP-1";
      description = "Display output to capture. Encoder, GPU device and capture backend stay in settings.";
    };
    proxy = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Expose the authenticated web UI on TCP 8282. The first visit creates the account; credentials are not configured here.";
    };
    settings = lib.mkOption {
      type = lib.types.attrsOf lib.types.anything;
      default = { };
      description = "Instance-specific Sunshine settings, such as the capture backend and GPU. Do not put passwords or client certificates here.";
    };
  };

  config = lib.mkMerge [
    {
      assertions = [
        {
          assertion = !cfg.enable || config.my.desktop.enable;
          message = "my.sunshine.enable requires my.desktop.enable; a headless host has no session to stream.";
        }
        {
          assertion =
            !cfg.virtual
            || (
              cfg.enable && cfg.capture == null && !(cfg.settings ? capture) && !(cfg.settings ? output_name)
            );
          message = "my.sunshine.virtual requires Sunshine and sets its own capture backend and output.";
        }
        {
          assertion = !cfg.virtual || !config.services.sunshine.capSysAdmin;
          message = "Virtual Sunshine uses unprivileged Niri screencopy, not privileged KMS capture.";
        }
      ];
    }
    (lib.mkIf (config.my.desktop.enable && cfg.enable) {
      services.sunshine = {
        enable = true;
        package = lib.mkDefault (
          pkgs.sunshine.overrideAttrs (old: {
            patches =
              (old.patches or [ ])
              ++ [ ../../pkgs/sunshine-stable-linux-tray-menu.patch ]
              ++ lib.optional cfg.virtual ../../pkgs/sunshine-virtual-output.patch;
            passthru = (old.passthru or { }) // {
              strictVirtualOutput = cfg.virtual;
            };
          })
        );
        autoStart = lib.mkDefault true;
        capSysAdmin = lib.mkDefault (!cfg.virtual);
        openFirewall = lib.mkDefault true;
        settings = {
          origin_web_ui_allowed = "lan";
          upnp = "disabled";
        }
        // lib.optionalAttrs (cfg.capture != null) { output_name = cfg.capture; }
        // cfg.settings
        // lib.optionalAttrs cfg.virtual {
          capture = "wlr";
          output_name = virtualOutput;
        };
      };

      services.nginx = lib.mkIf cfg.proxy {
        enable = true;
        virtualHosts.sunshine-proxy = {
          listen = [
            {
              addr = "0.0.0.0";
              port = 8282;
            }
          ];
          locations."/" = {
            proxyPass = "https://127.0.0.1:${webPort}";
            extraConfig = ''
              proxy_set_header Host "127.0.0.1:${webPort}";
              proxy_set_header Origin "https://127.0.0.1:${webPort}";
              proxy_set_header Referer "https://127.0.0.1:${webPort}/";
              proxy_set_header X-Real-IP "127.0.0.1";
              proxy_set_header X-Forwarded-For "127.0.0.1";
              proxy_http_version 1.1;
              proxy_set_header Upgrade $http_upgrade;
              proxy_set_header Connection "upgrade";
            '';
          };
        };
      };
      networking.firewall.allowedTCPPorts = lib.mkIf cfg.proxy [ 8282 ];
    })
    (lib.mkIf (config.my.desktop.enable && cfg.enable && cfg.virtual) {
      assertions = [
        {
          assertion = config.services.sunshine.package.strictVirtualOutput or false;
          message = "Virtual Sunshine requires the package that refuses physical-output fallback.";
        }
      ];
      boot.extraModulePackages = [ (config.boot.kernelPackages.callPackage ./sunshine-vkms.nix { }) ];
      systemd.services.sunshine-virtual-display = {
        description = "Create the Sunshine virtual DRM connector without an EDID plug";
        wantedBy = [ "multi-user.target" ];
        before = [
          "display-manager.service"
          "greetd.service"
        ];
        # On a live switch NixOS kmod normally searches the booted tree first.
        # The aggregate for this configuration contains the new module and its dependencies.
        environment.MODULE_DIR = "${config.system.modulesTree}/lib/modules";
        serviceConfig = {
          Type = "oneshot";
          RemainAfterExit = true;
          ExecStart = "${pkgs.kmod}/bin/modprobe vkms";
        };
      };
      my.desktop.niri.outputs = ''
        output "${virtualOutput}" {
            mode "1920x1080@60.000"
            scale 1
            position x=-1920 y=0
        }
      '';
      systemd.user.services.sunshine = {
        after = [ "niri.service" ];
        partOf = [ "niri.service" ];
        unitConfig.ConditionEnvironment = [
          "XDG_CURRENT_DESKTOP=niri"
          "WAYLAND_DISPLAY"
        ];
        serviceConfig.ExecStartPre = virtualReady;
      };
    })
  ];
}
