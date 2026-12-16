# The only device transport available to these read-only profile calls is
# the supervising process. File descriptors 3/4 carry one line per request.
exec 3>&1 4<&0 5>result
exec >/dev/null </dev/null
# Standalone BusyBox ash can prefer its built-in awk over PATH. Use the
# runner's selected awk for profiles that use powers, e.g. LTE bit masks.
_profile_awk="$RES/bin/awk"
awk() { "$_profile_awk" "$@"; }
. ./framework
sms_tool() {
    while [ "$#" -gt 0 ] && [ "$1" != at ]; do shift; done
    [ "$#" -ge 2 ] || return 1
    at_query /dev/null "$2"
}
at_query() {
    local state
    printf '%s\n' "$2" >&3
    IFS= read -r state <&4 && [ "$state" = ok ] || return 1
    cat reply
}
# vendorproduct.gcom only supplies identity fields that MM already exposes.
# Keep the profile parser independent of the host's serial devices.
gcom() {
    case "$*" in *vendorproduct.gcom) printf '+CGMM: %s\n' "$MODEL" ;; *) return 1 ;; esac
}
at_static() { at_query "$DEVICE" "$2"; }
getdevicevendorproduct() { echo "$VIDPID"; }
soc_modem_model() { echo "$MODEL"; }
uci() { return 1; }
emit() { printf '%s\0%s\0' "$1" "$2" >&5; }
DEVICE=/dev/null
_DEVICE=$DEVICE
PROFILE_AT_TRANSPORT=1
_PORT_OK=1
REG=1
REGOK=1
saved_ifs=$IFS
if [ "$1" = metrics ]; then
    . "$RES/modem/$2"
    IFS=$saved_ifs
    for field in $FIELDS; do
        eval "value=\$$field"
        [ -z "$value" ] || emit "$field" "$value"
    done
else
    RES="$RES/modemband"
    . "$RES/$2"
    IFS=$saved_ifs
    _DEVICE=$DEVICE
    if command -v bands_read_snapshot >/dev/null; then bands_read_snapshot; fi
    for suffix in '' 3g 2g 5gnsa 5gsa; do
        if [ "$suffix" = 3g ] && command -v bands3g_snapshot >/dev/null; then
            bands3g_snapshot || continue
            supported=$_B3_SUPPORTED
            current=$_B3_ENABLED
        else
            supported=$("getsupportedbands$suffix")
            case "$supported" in ""|Unsupported) continue ;; esac
            current=$("getbands$suffix")
        fi
        emit "supported$suffix" "$supported"
        emit "enabled$suffix" "$current"
    done
    if [ "$AUDIT" = 1 ]; then emit info "$(getinfo)"; fi
    emit modes "$(getsupportedmodes)"
    emit currentmode "$(getmode)"
fi
emit _complete 1
exit 0
