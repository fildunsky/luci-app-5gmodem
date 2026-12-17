# The only device transport available to these profile calls is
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
    if [ -n "$CELL_REQUEST" ]; then
        [ "$_CELLLOCK_WRITEONLY" != 1 ] || exit 1
        CELL_TRIAL_OWNER=1
        if [ "$CELL_REQUEST" != get ]; then
            before=$(getcelllock) || exit 1
            case "$before" in off|cell\ *|arfcn\ *) ;; *) exit 1 ;; esac
            [ -z "$CELL_EXPECTED" ] || [ "$before" = "$CELL_EXPECTED" ] || exit 1
            set -- $CELL_REQUEST
            setcelllock "$@" || exit 1
        fi
        value=$(getcelllock) || exit 1
        [ "$value" != Unsupported ] || exit 1
        [ "$CELL_REQUEST" = get ] || [ "$CELL_REQUEST" = "$value" ] || exit 1
        emit celllock "$value"
        if [ -n "$_DW_PAIR_MODEL" ] && {
            ! _dw_pair_fw "$(_dw_fw)" || { [ "$_DW_PAIR_MODEL" = 81e4 ] && [ "${value%% *}" = arfcn ]; }
        }; then
            emit earfcn_only 1
        elif [ -n "$_DW_PAIR_MODEL" ]; then
            emit earfcn_only 0
        fi
        emit _complete 1
        exit 0
    fi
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
