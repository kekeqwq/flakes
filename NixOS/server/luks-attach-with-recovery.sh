# Run inside the generated cryptsetup oneshot, before its dependent jobs see a
# failure. Both credential prompts belong to systemd; never read stdin here.
set -eu
native=$1 name=$2 device=$3 opts=$4
if "$native" attach "$name" "$device" - "$opts"; then
	exit 0
else
	rc=$?
fi
# Do not turn an interrupted/stopped helper into another credential request.
((rc < 126)) || exit "$rc"
printf 'Native cryptroot attach failed (%s); trying the independent LUKS recovery passphrase.\n' "$rc" >&2
# Even without fido2-device=auto, systemd 262 can probe LUKS2 token plugins
# before asking for a passphrase. Do not ask for the same timed-out touch again.
export SYSTEMD_CRYPTSETUP_USE_TOKEN_MODULE=0
exec "$native" attach "$name" "$device" - 'luks,tries=0,timeout=0,password-cache=no'
