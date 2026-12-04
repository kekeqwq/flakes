# Control flow only; no device, token, keyslot or password is accessed.
set -eu
adapter=$1
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export CALLS="$tmp/calls" FIRST SECOND
unset SYSTEMD_CRYPTSETUP_USE_TOKEN_MODULE
printf '#!%s\n' "$BASH" > "$tmp/native"
cat >> "$tmp/native" <<'STUB'
set -eu
printf '%s:%s\n' "${SYSTEMD_CRYPTSETUP_USE_TOKEN_MODULE-unset}" "$*" >> "$CALLS"
if [[ -n ${SYSTEMD_CRYPTSETUP_USE_TOKEN_MODULE+x} ]]; then exit "$SECOND"; fi
exit "$FIRST"
STUB
chmod +x "$tmp/native"
opts='tries=0,fido2-device=auto,fido2-pin=no,fido2-up=yes,fido2-uv=no,token-timeout=10s'
first_line="unset:attach cryptroot /not-a-disk - $opts"
second_line='0:attach cryptroot /not-a-disk - luks,tries=0,timeout=0,password-cache=no'
check() {
	FIRST=$1 SECOND=$2
	: > "$CALLS"
	local got=0
	"$BASH" "$adapter" "$tmp/native" cryptroot /not-a-disk "$opts" || got=$?
	[[ $got == "$3" && $(<"$CALLS") == "$4" ]]
}
check 0 77 0 "$first_line"
check 1 0 0 "$first_line"$'\n'"$second_line"
check 1 7 7 "$first_line"$'\n'"$second_line"
check 143 0 143 "$first_line"
