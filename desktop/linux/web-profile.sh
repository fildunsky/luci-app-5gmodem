# Linux adapter for the installed OpenWrt HiLink functions. The caller has
# verified an on-link USB interface. Do not query or change the host UCI.
umask 077
CFG=5gmodem
UA=5gmodem
CACHE_DIR=.
. ./shared.sh || exit 1
_addr_for() { printf '%s' "$PEER"; }
_netdev_for() { printf '%s' "$USB_INTERFACE"; }
_srcip_for() { printf 'if!%s' "$USB_INTERFACE"; }
_hl_src() { _srcip_for; }
uci() {
    [ "$1 $2" = '-q get' ] || return 1
    case "$3" in
        *.vidpid) printf '%s' "$USB_ID" ;;
        *.kind) echo hilink ;;
        *.netdev) _netdev_for ;;
        *.at_port) [ -n "$PROFILE_PORT" ] && printf '%s' "$PROFILE_PORT" ;;
        *.active_modem) printf '%s' "$USB_PATH" ;;
        *) return 1 ;;
    esac
}
_web_api() { printf '%s' "$WEB_API"; }
olax_mt60_usb() { [ "$WEB_API" = mt60 ]; }
logger() { :; }
# Measurements collected by the Linux USB adapter. No shell command is
# forwarded to a modem. The OpenWrt web profile parses the replies.
at_query() {
    [ -n "$PROFILE_PORT" ] && [ "$1" = "$PROFILE_PORT" ] || return 1
    case "$2" in
        AT+ZEMSCIQ=1) printf '%s\n' "$ZEMSCIQ" ;;
        AT+ZSINR) printf '%s\n' "$ZSINR" ;;
        AT+ZRSSI) printf '%s\n' "$ZRSSI" ;;
        AT+CGACT\?) printf '%s\n' "$CGACT" ;;
        *) return 1 ;;
    esac
}
# The OpenWrt wrapper closes high-numbered shell descriptors unsupported by dash.
_adb_to() {
    case "$2" in devices|-s) ;; *) return 1 ;; esac
    _at_t="$1"; shift
    _5GM_ADB=1 timeout "$_at_t" adb "$@" 2>/dev/null
}
curl() {
    # Never follow a proxy, system curlrc or redirects away from this USB modem.
    command curl -q --noproxy '*' --proto '=http' --max-filesize 1048576 --connect-timeout 2 "$@" --interface "if!$USB_INTERFACE"
}
# The ZTE metrics parser reads individual JSON fields. Only simple scalar
# selectors are used here. OpenWrt uses its native jsonfilter.
jsonfilter() {
    "$PYTHON" -ISc 'import json,sys
data=json.load(sys.stdin)
for key in sys.argv[1].removeprefix("@.").split("."):
    if key == "results[0]" and isinstance(data,dict):
        items = data.get("results")
        data = items[0] if isinstance(items,list) and items else None
    else:
        data = data.get(key) if isinstance(data, dict) else None
if isinstance(data,(str,int,float)):
    print(data)' "$2" 2>/dev/null
}
# A ZTE snapshot can require 50+ lookups. Keep a single record per scalar
# in this shell only, without evaluating modem text or writing SIM data to disk.
_zj_prepare() {
    _zj_source="$1"
    _zj_lines=$(printf '%s' "$1" | "$PYTHON" -ISc 'import json,sys
data=json.load(sys.stdin)
if not isinstance(data, dict):
    sys.exit(1)
for key, value in data.items():
    if not key.isascii() or not key.replace("_","").isalnum():
        continue
    if isinstance(value, (str,int,float)):
        text=str(value)
        if not any(c in text for c in "\r\n\0"):
            print(key+"="+text)' 2>/dev/null) || return 1
}
_zj() {
    if [ -n "$_zj_source" ] && [ "$1" = "$_zj_source" ]; then
        while IFS= read -r _zj_line; do
            case "$_zj_line" in
                "$2="*) printf '%s\n' "${_zj_line#*=}"; return ;;
            esac
        done <<ZJ_FIELDS
$_zj_lines
ZJ_FIELDS
    else
        printf '%s' "$1" | jsonfilter -e "@.$2"
    fi
}
_web_user() { printf '%s' "$WEB_USER"; }
_web_pass() { printf '%s' "$WEB_PASS"; }
_web_set() { [ "$1" ] && [ "$operation" = login ]; }
operation="$1"; shift
if [ "$WEB_API" = mm200 ]; then
    case "$operation" in
        metrics) mm200_metrics_json "$USB_PATH"; exit $? ;;
        smsread) _mark_sms "$1" "$USB_PATH"; exit $? ;;
        ussd) _mark_ussd "$1" "$USB_PATH"; exit $? ;;
        *) exit 1 ;;
    esac
fi
if [ "$operation" = login ]; then
    IFS= read -r WEB_USER && IFS= read -r WEB_PASS || exit 1
    case "$WEB_API" in
        asr) _asr_login "$PEER" "$USB_PATH" || exit 1 ;;
        zte|mt60) _zte_login "$PEER" "$USB_PATH" >/dev/null || exit 1 ;;
        *) _sess_new "$PEER" "$USB_INTERFACE" "$USB_PATH" >/dev/null || exit 1
           _hl_login "$PEER" "$USB_INTERFACE" "$USB_PATH" >/dev/null || exit 1 ;;
    esac
    echo ok; exit 0
fi
# A read or failed action must never try factory credentials.
_hl_login() { return 1; }
_zte_login() { return 1; }
_zte_login_jar() { return 1; }
_tenda_login() { return 1; }
_asr_login() { return 1; }
if [ "$WEB_API" = asr ]; then
    [ "$operation" = metrics ] || exit 1
    if [ -s "$(_asr_ck "$PEER" "$USB_PATH")" ]; then
        asr_metrics_json "$USB_PATH" && exit 0
    fi
    echo '{"backend":"hilink","web_auth":"fail"}'
    exit 0
fi
if [ "$WEB_API" = zte ] || [ "$WEB_API" = mt60 ]; then
    case "$operation" in
        debug) _zte_device_mode "$USB_PATH" 1 debug; exit $? ;;
        getmode) zte_getmode "$USB_PATH"; exit $? ;;
        setmode) zte_setmode "$1" "$USB_PATH"; exit $? ;;
        smsread)
            zte_sms_list "$1" "$USB_PATH" || exit 1
            # A locked web panel returns an empty scalar instead of the messages array.
            printf '%s' "$_zs_r" | grep -Eq '"messages"[[:space:]]*:[[:space:]]*\['
            exit $? ;;
        smssend) zte_sms_send "$1" "$2" "$USB_PATH"; exit $? ;;
        smsdel) zte_sms_delete "$1" "$USB_PATH"; exit $? ;;
        restart) _zte_post_auth "$PEER" 'goformId=REBOOT_DEVICE' "$USB_PATH" >/dev/null && echo OK; exit $? ;;
    esac
fi
case "$operation" in
    metrics)
        case "$WEB_API" in
            yota-zte) yota_metrics_json "$USB_PATH" || zte_metrics_json "$USB_PATH" ;;
            zte|mt60) zte_metrics_json "$USB_PATH" ;;
            *) metrics_json "$USB_PATH" ;;
        esac ;;
    restart) api_post /api/device/control '<Control>1</Control>' "$USB_PATH" | xval response ;;
    smscount) api_get /api/sms/sms-count "$USB_PATH" | _huawei_sms_usage ;;
    smsread) sms_list "$1" "$USB_PATH" ;;
    smssend) sms_send "$1" "$2" "$USB_PATH" ;;
    smsdel) sms_delete "$1" "$USB_PATH" ;;
    ussd) hl_ussd "$1" "$USB_PATH" ;;
    getmode|getbands|getbands3g|getbands2g|supbands|supbands2g|supbands3g)
        "hl_$operation" "$USB_PATH" ;;
    setmode|setbands|setbands3g|setbands2g)
        # A failed read must not reset the other radio technologies to auto.
        before=$(api_get /api/net/net-mode "$USB_PATH") || exit 1
        for tag in NetworkMode NetworkBand LTEBand; do
            case "$(printf '%s' "$before" | xval "$tag")" in ''|*[!0-9A-Fa-f]*) exit 1 ;; esac
        done
        "hl_$operation" "$1" "$USB_PATH" ;;
    *) exit 1 ;;
esac
