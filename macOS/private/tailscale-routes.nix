{
  config,
  lib,
  pkgs,
  ...
}:
let
  tailnet = "tail5e192.ts.net";
  dns = "fd7a:115c:a1e0::53";
  resolver = "nameserver ${dns}\n";
  tailscale = lib.getExe' config.services.tailscale.package "tailscale";
  jq = lib.getExe pkgs.jq;
  repair = pkgs.writeShellScript "tailscale-local-route-check" ''
    set -eu
    umask 077
    state=/var/run/flakes-tailscale-routes
    subnet=192.168.2.0/24

    field() { /usr/bin/awk -v key="$1:" '$1 == key {print $2; exit}'; }
    iface() { field interface <<< "$1"; }
    route_for() { /sbin/route -n get "$1" 2>/dev/null || true; }
    # A default or covering route is not the specific route we manage.
    exact() {
      if [[ "$1" == -host ]]; then
        local flags
        flags=$(field flags <<< "$3")
        # Darwin can clone a covering gateway route into a scoped host cache
        # entry. It does not prevent adding an explicit tunnel host route.
        [[ $(field destination <<< "$3") == "$2" ]] &&
          [[ "$flags" == *HOST* && "$flags" != *WASCLONED* ]]
      else
        [[ $(field destination <<< "$3") == 192.168.2.0 &&
           $(field mask <<< "$3") == 255.255.255.0 ]]
      fi
    }

    status=$(${tailscale} status --json) || exit 0
    running=$(printf '%s\n' "$status" | ${jq} -r '.BackendState == "Running" and .TUN == true')
    tunnel= home_route=
    if [[ "$running" == true ]]; then
      self=$(printf '%s\n' "$status" | ${jq} -er '.Self.TailscaleIPs | map(select(contains(":"))) | first') || exit 0
      path=$(/sbin/route -n get -inet6 ${dns} 2>/dev/null) || exit 0
      tunnel=$(iface "$path")
      [[ "$tunnel" =~ ^utun[0-9]+$ ]] || exit 0
      /sbin/ifconfig "$tunnel" | /usr/bin/awk -v self="$self" '
        $1 == "inet6" && $2 == self { found=1 } END { exit !found }' || exit 0
      if printf '%s\n' "$status" | ${jq} -e --arg name openwrt.${tailnet}. --arg subnet "$subnet" '
          any(.Peer[]?; (.DNSName | ascii_downcase) == $name and ((.PrimaryRoutes // []) | index($subnet)) != null)
        ' >/dev/null && ${tailscale} debug prefs | ${jq} -e '.RouteAll == true' >/dev/null; then
        # On the home LAN use the directly connected subnet, not the relay.
        if ! /sbin/ifconfig -u | /usr/bin/awk '
          /^[^[:space:]]/ { device=$1 }
          $1 == "inet" && $2 ~ /^192\.168\.2\./ && device !~ /^utun/ { found=1 }
          END { exit !found }'; then
          home_route=$subnet
        fi
      fi
    fi

    reconcile() {
      local slot=$1 kind=$2 desired=$3 record old old_tun current
      record="$state/$slot"
      if [[ -f "$record" ]]; then
        read -r old old_tun < "$record" || return 1
        [[ "$old_tun" =~ ^utun[0-9]+$ ]] || return 1
        if [[ "$kind" == -host ]]; then
          [[ "$old" =~ ^100\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || return 1
        else
          [[ "$old" == "$subnet" ]] || return 1
        fi
        if [[ "$old" != "$desired" || "$old_tun" != "$tunnel" ]]; then
          current=$(route_for "$old")
          if exact "$kind" "$old" "$current" && [[ $(iface "$current") == "$old_tun" ]]; then
            /sbin/route -n delete "$kind" "$old" -interface "$old_tun" || return 1
          fi
          /bin/rm -f "$record"
        fi
      fi
      [[ -n "$desired" ]] || return 0
      current=$(route_for "$desired")
      # If there's already a specific route on another interface, do not
      # replace it. Add only missing routes, and remember only our additions.
      if [[ $(iface "$current") == "$tunnel" ]] || exact "$kind" "$desired" "$current"; then return 0; fi
      /bin/mkdir -p "$state" || return 1
      /sbin/route -n add "$kind" "$desired" -interface "$tunnel" || return 1
      printf '%s %s\n' "$desired" "$tunnel" > "$record"
    }

    peer_ipv4() {
      local ip
      ip=$(printf '%s\n' "$status" | ${jq} -r --arg name "$1.${tailnet}." '
        [.Peer[]? | select(.DNSName == $name) | .TailscaleIPs[]? | select(test("^100\\."))] | first // ""') || return 1
      if [[ "$ip" =~ ^100\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then printf '%s\n' "$ip"; fi
    }

    rc=0
    # Include offline peers: prepare routes for both SSH and native Rex HTTPS.
    for peer in pc surface rex-iphone rex-ipad rex-vpc; do
      desired=
      if [[ -n "$tunnel" ]]; then desired=$(peer_ipv4 "$peer") || { rc=1; continue; }; fi
      reconcile "$peer" -host "$desired" || rc=1
    done
    reconcile openwrt -net "$home_route" || rc=1
    exit "$rc"
  '';
in
{
  environment.etc."resolver/${tailnet}" = lib.mkIf config.services.tailscale.enable {
    # Scope the IPv6 MagicDNS endpoint to this tailnet. Leave Surge's global
    # resolver and the default nix-darwin ts.net rule unchanged.
    text = resolver;
    knownSha256Hashes = [ (builtins.hashString "sha256" resolver) ];
  };

  launchd.daemons.tailscale-subnet-route-check = lib.mkIf config.services.tailscale.enable {
    serviceConfig = {
      Program = "/bin/bash";
      ProgramArguments = [
        "/bin/bash"
        "${repair}"
      ];
      RunAtLoad = true;
      StartInterval = 30;
      StandardOutPath = "/var/log/tailscale-subnet-route-check.log";
      StandardErrorPath = "/var/log/tailscale-subnet-route-check.log";
    };
  };
}
