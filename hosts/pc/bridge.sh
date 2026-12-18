#!/usr/bin/env bash
# Attended, one-time NetworkManager migration on pc. Never run from activation.
# prepare -> try -> reconnect from the Mac -> confirm. No confirmation = revert.
set -euo pipefail
export LC_ALL=C
umask 077
nic=enp9s0
state=${XDG_RUNTIME_DIR:?}/pc-br0
nm=org.freedesktop.NetworkManager
obj=/org/freedesktop/NetworkManager
watch=pc-br0-restore
[[ $(hostname) == pc && $(id -un) == keke && $XDG_RUNTIME_DIR == /run/user/$(id -u) ]]
exec 9>"$state.lock"
flock -w 10 9

get() { nmcli -e no -g "$1" device show "$2"; }
prop() { nmcli -e no -g "$1" connection show uuid "$2"; }
call() { busctl --system --timeout=10s call "$nm" "$obj" "$nm" "$@"; }
saved() {
	nmcli -t -e no -f UUID,FILENAME connection show | grep -F "$1:/etc/NetworkManager/system-connections/" >/dev/null
}
direct() {
	[[ $(get GENERAL.CON-UUID "$nic") == "$old" && ! -e /sys/class/net/$nic/master ]]
	[[ $(get IP4.GATEWAY "$nic") == 192.168.2.1 ]]
	saved "$old"
}
check() {
	[[ $(get GENERAL.CON-UUID br0) == "$bridge" && $(get GENERAL.CON-UUID "$nic") == "$port" ]]
	[[ /sys/class/net/$nic/master -ef /sys/class/net/br0 ]]
	[[ $(</sys/class/net/br0/address) == "$mac" && $(</sys/class/net/$nic/address) == "$mac" ]]
	[[ -z $(ip -4 -o addr show dev "$nic") && $(get IP4.GATEWAY br0) == 192.168.2.1 ]]
	ip -4 route show default | grep '^default via 192\.168\.2\.1 dev br0 proto dhcp '
	nmcli -t -e no -f DHCP4.OPTION dev show br0 | grep -Fi "dhcp_client_identifier = 01:$mac" >/dev/null
	ping -I br0 -c 2 -W 2 192.168.2.1 >/dev/null
	systemctl is-active --quiet sshd
	systemctl is-active --quiet tailscaled
	systemctl --user is-active --quiet rex
	echo 'br0: host DHCP identity, gateway and local services OK'
}

if [[ ${1-} == prepare ]]; then
	[[ ! -e $state && ! -e /sys/class/net/br0 && ! -e /sys/class/net/$nic/master ]]
	[[ $(loginctl show-user keke -p Linger --value) == yes ]]
	[[ $(</sys/class/net/$nic/addr_assign_type) == 0 && $(</sys/class/net/$nic/carrier) == 1 ]]
	[[ $(get GENERAL.CONNECTION "$nic") == 'Wired connection 1' ]]
	old=$(get GENERAL.CON-UUID "$nic")
	mac=$(</sys/class/net/$nic/address)
	[[ $(prop ipv4.method "$old") == auto && $(prop connection.autoconnect "$old") == yes ]]
	[[ $(prop connection.autoconnect-priority "$old") == -999 && $(get IP4.GATEWAY "$nic") == 192.168.2.1 ]]
	[[ $(nmcli -t -f NAME,TYPE connection show | grep -E '^(pc-br0|.*:(802-3-ethernet|bridge)$)') == 'Wired connection 1:802-3-ethernet' ]]
	[[ $(busctl --system get-property "$nm" "$obj" "$nm" Checkpoints) == 'ao 0' ]]
	# Preserve the generated direct-wired profile before a port replaces it.
	if ! saved "$old"; then
		path=$(nmcli -t -f UUID,DBUS-PATH con show | awk -F: -v id="$old" '$1 == id {print $2}')
		busctl --system call "$nm" "$path" "$nm.Settings.Connection" Save
	fi
	direct
	mkdir -m 700 "$state"
	install -m 700 "$0" "$state/bridge.sh"
	bridge=$(</proc/sys/kernel/random/uuid)
	port=$(</proc/sys/kernel/random/uuid)
	printf '%s %s %s %s\n' "$old" "$mac" "$bridge" "$port" >"$state/ids"
	# In-memory only until confirmation. Do not start DHCP on the port.
	nmcli con add save no type bridge con-name pc-br0 ifname br0 connection.uuid "$bridge" \
		autoconnect no connection.autoconnect-priority 100 connection.autoconnect-ports 0 \
		bridge.stp no bridge.mac-address "$mac" ipv4.method auto ipv4.may-fail no \
		ipv4.dhcp-client-id mac ipv4.dhcp-hostname pc ipv4.route-metric 100 ipv6.method auto >/dev/null
	nmcli con add save no type ethernet con-name pc-br0-uplink ifname "$nic" connection.uuid "$port" \
		autoconnect no connection.autoconnect-priority 100 controller "$bridge" port-type bridge >/dev/null
	[[ $(prop connection.controller "$port") == "$bridge" && $(prop connection.port-type "$port") == bridge ]]
	[[ $(prop connection.autoconnect "$port") == no && $(prop connection.autoconnect "$bridge") == no ]]
	direct
	echo 'Saved original; inactive bridge and port staged in memory only.'
	exit 0
fi

read -r old mac bridge port <"$state/ids"
case ${1-} in
try)
	direct
	[[ ! -e $state/start && ! -e $state/done ]]
	# The timer survives SSH loss and does not depend on the NM checkpoint.
	systemd-run --user --unit="$watch" --on-active=210s --timer-property=AccuracySec=1s \
		bash "$state/bridge.sh" revert
	systemctl --user is-active --quiet "$watch.timer"
	cut -d. -f1 /proc/uptime >"$state/start"
	cp=$(call CheckpointCreate aouu 1 "$(get GENERAL.DBUS-PATH "$nic")" 180 0 | cut -d'"' -f2)
	[[ $cp == "$obj"/Checkpoint/* ]]
	printf '%s\n' "$cp" >"$state/checkpoint"
	busctl --system get-property "$nm" "$cp" "$nm.Checkpoint" RollbackTimeout
	systemd-run --user --unit=pc-br0-trial --on-active=3s --timer-property=AccuracySec=1s \
		bash "$state/bridge.sh" activate
	;;
activate)
	[[ ! -e $state/done ]]
	systemctl --user is-active --quiet "$watch.timer"
	busctl --system get-property "$nm" "$(<"$state/checkpoint")" "$nm.Checkpoint" RollbackTimeout
	direct
	nmcli -w 0 con up uuid "$bridge"
	nmcli -w 35 con up uuid "$port" ifname "$nic"
	;;
check) check ;;
confirm)
	# Only after fresh LAN SSH, tailnet SSH, HTTPS and Rex checks from the Mac.
	[[ ! -e $state/done ]]
	systemctl --user is-active --quiet "$watch.timer"
	cp=$(<"$state/checkpoint")
	[[ $(busctl --system get-property "$nm" "$cp" "$nm.Checkpoint" RollbackTimeout) == 'u 180' ]]
	(($(cut -d. -f1 /proc/uptime) - $(<"$state/start") < 120))
	check
	nmcli -w 10 con mod uuid "$port" connection.autoconnect yes
	nmcli -w 10 con mod uuid "$bridge" connection.autoconnect-ports 1 connection.autoconnect yes
	for id in "$bridge" "$port" "$old"; do
		saved "$id"
		[[ $(prop connection.autoconnect "$id") == yes ]]
	done
	check
	call CheckpointDestroy o "$cp"
	touch "$state/done"
	systemctl --user stop "$watch.timer"
	echo 'Persistent bridge and uplink saved. Both rollback guards disarmed.'
	;;
revert)
	[[ ! -e $state/done ]] || exit 0
	if [[ -s $state/checkpoint ]]; then
		call CheckpointRollback o "$(<"$state/checkpoint")" || true
	fi
	# Only the two random UUIDs created by this invocation are disposable.
	for id in "$port" "$bridge"; do
		nmcli -w 10 con delete uuid "$id" || true
	done
	if [[ $(get GENERAL.CON-UUID "$nic") != "$old" || $(get IP4.GATEWAY "$nic") != 192.168.2.1 ]]; then
		nmcli -w 45 con up uuid "$old" ifname "$nic"
	fi
	direct
	echo 'Restored original wired network.'
	;;
*)
	echo 'Use prepare, try, check, confirm or revert.' >&2; exit 2
	;;
esac
