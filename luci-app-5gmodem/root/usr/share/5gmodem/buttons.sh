#!/bin/sh

. /usr/share/5gmodem/lib.sh 2>/dev/null
CFG=5gmodem
LEDS_DIR="${LEDS_DIR:-/sys/class/leds}"

_sid() { echo "btn_$(echo "$1" | sed 's/[^A-Za-z0-9]/_/g')"; }

_led_color() {
	case "$1" in *:*) _c="${1%%:*}" ;; *) _c="" ;; esac
	case "$_c" in
		red|green|blue|white|amber|orange|yellow|cyan|purple|violet|pink|magenta) echo "$_c" ;;
		*) echo "" ;;
	esac
}

_led_max() {
	_m=$(cat "$LEDS_DIR/$1/max_brightness" 2>/dev/null)
	case "$_m" in ''|*[!0-9]*|0) _m=255 ;; esac
	printf '%s' "$_m"
}

_led_dummy() {
	case "$1" in *-phy[0-9]*) return 0 ;; esac
	case "$1" in
		white:power)
			case "$(cat /tmp/sysinfo/board_name 2>/dev/null)" in
				*almond*) return 0 ;;
			esac ;;
	esac
	return 1
}

_led_sec() {
	for _ls in $(uci show system 2>/dev/null | sed -n 's/^system\.\([^.=]*\)=led$/\1/p'); do
		[ "$(uci -q get "system.$_ls.sysfs")" = "$1" ] && { printf '%s' "$_ls"; return 0; }
	done
	return 1
}

_led_detach() {
	_name="$1"; [ -n "$_name" ] || return 0
	_sec=$(_led_sec "$_name")
	if [ -z "$_sec" ]; then
		_sec=$(uci add system led 2>/dev/null) || return 0
		uci -q set "system.$_sec.name=$_name"
		uci -q set "system.$_sec.sysfs=$_name"
	fi
	uci -q set "system.$_sec.trigger=none"
}

_apply_leds() {
	_al_dirty=0
	for _kv in $1; do
		_ln="${_kv%=*}"; _lv="${_kv##*=}"
		[ -n "$_ln" ] || continue
		_led_dummy "$_ln" && continue
		[ -e "$LEDS_DIR/$_ln/brightness" ] || continue
		[ -e "$LEDS_DIR/$_ln/trigger" ] && printf 'none' > "$LEDS_DIR/$_ln/trigger" 2>/dev/null
		if [ "$_lv" = "1" ]; then
			printf '%s' "$(_led_max "$_ln")" > "$LEDS_DIR/$_ln/brightness" 2>/dev/null
		else
			printf '0' > "$LEDS_DIR/$_ln/brightness" 2>/dev/null
		fi
		_al_sec=$(_led_sec "$_ln")
		[ -n "$_al_sec" ] || continue
		[ "$(uci -q get "system.$_al_sec.default")" = "$_lv" ] && continue
		uci -q set "system.$_al_sec.default=$_lv"
		_al_dirty=1
	done
	[ "$_al_dirty" = 1 ] && uci -q commit system
	return 0
}

_svc_running() { svc_running "$1"; }

_code_name() {
	case "$1" in
		256) echo BTN_0;; 257) echo BTN_1;; 258) echo BTN_2;; 259) echo BTN_3;;
		260) echo BTN_4;; 261) echo BTN_5;; 262) echo BTN_6;; 263) echo BTN_7;;
		264) echo BTN_8;; 265) echo BTN_9;;
		408) echo reset;; 529) echo wps;; 247) echo rfkill;; 116) echo power;;
		*) echo "";;
	esac
}

_dts_buttons() {
	_force_key=0
	case "$(cat /tmp/sysinfo/board_name 2>/dev/null)" in
		huasifei,wh3000*) _force_key=1 ;;
	esac
	_dtb=/sys/firmware/devicetree/base
	for _cf in "$_dtb"/*/compatible "$_dtb"/*/*/compatible; do
		[ -f "$_cf" ] || continue
		tr '\0' '\n' 2>/dev/null < "$_cf" | grep -qxE 'gpio-keys|gpio-keys-polled' || continue
		_kd="${_cf%/compatible}"
		for _b in "$_kd"/*/; do
			[ -f "${_b}linux,code" ] || continue
			_hex=$(hexdump -v -e '/1 "%02x"' "${_b}linux,code" 2>/dev/null)
			[ -n "$_hex" ] || continue
			_nm=$(_code_name "$((0x$_hex))")
			[ -n "$_nm" ] || continue
			_lbl=""; [ -f "${_b}label" ] && _lbl=$(tr -d '\0' < "${_b}label")
			_type=button
			if [ "$_force_key" != 1 ] && [ -f "${_b}linux,input-type" ]; then
				_ith=$(hexdump -v -e '/1 "%02x"' "${_b}linux,input-type" 2>/dev/null)
				[ "$((0x${_ith:-0}))" = 5 ] && _type=switch
			fi
			printf '%s\t%s\t%s\n' "$_nm" "$_lbl" "$_type"
		done
	done
}

_is_system() { [ "$1" = "reset" ]; }

_json_esc() { sed 's/\\/\\\\/g; s/"/\\"/g'; }

# Extensions: buttons.d/*.sh redefine these hooks. Contract: docs/subsystems/extensions.md
_STATES="pressed released"	# button states with an action
_ext_buttons() { cat; }		# filter of the detected buttons: name<TAB>label<TAB>type
_ext_cond() { return 3; }	# $1 command -> 0 on, 1 off, 2 unknown, 3 not mine
_ext_detect() { :; }		# extra members of the detect JSON, each followed by a comma
_ext_run() { :; }		# $1 button, $2 state; non-zero: skip the action
_ext_cmd() { return 1; }	# extra verbs, "$@"; non-zero: not mine
for _x in /usr/share/5gmodem/buttons.d/*.sh; do [ -f "$_x" ] && . "$_x"; done
_is_state() { case " $_STATES " in *" $1 "*) return 0 ;; esac; return 1; }

# $1 command -> 0 on (service running), 1 off, 2 unknown
_cond() {
	_ext_cond "$1"; _rc=$?
	[ "$_rc" = 3 ] || return "$_rc"
	_svc=$(printf '%s' "$1" | sed -n 's/.*svc[[:space:]]\{1,\}[a-z]\{1,\}[[:space:]]\{1,\}\([A-Za-z0-9_.-]\{1,\}\).*/\1/p')
	[ -n "$_svc" ] || _svc=$(printf '%s' "$1" | sed -n 's#.*/etc/init.d/\([A-Za-z0-9_.-]\{1,\}\).*#\1#p')
	[ -n "$_svc" ] && [ -x "/etc/init.d/$_svc" ] || return 2
	_svc_running "$_svc" || return 1
}

_sync_leds_all() {
	for _s in $(uci show "$CFG" 2>/dev/null | sed -n "s/^$CFG\.\([^.=]*\)=button\$/\1/p"); do
		for _st in $_STATES; do
			[ "$(uci -q get "$CFG.$_s.ct_$_st")" = "conditional" ] || continue
			_cond "$(uci -q get "$CFG.$_s.$_st")"
			case $? in
				0) _apply_leds "$(uci -q get "$CFG.$_s.leds_on_$_st")" ;;
				1) _apply_leds "$(uci -q get "$CFG.$_s.leds_off_$_st")" ;;
			esac
		done
	done
}

# same field names as "set" plus the uci options "setleds" writes
_save_field() {
	case "$1" in
		debounce|type_override|btntype) return 0 ;;
		ct_*|svc_*) _is_state "${1#*_}" ;;
		leds_on_*|leds_off_*) _is_state "${1#leds_*_}" ;;
		leds_*) _is_state "${1#leds_}" ;;
		*) _is_state "$1" ;;
	esac
}

# detach LEDs named in a "name=0|1 ..." spec from their system trigger, then resync conditional ones;
# globbing is off so a spec word like "*" cannot expand to file names
_leds_take() {
	[ -n "$1" ] || return 0
	note_foreign_uci system "buttons leds"
	_any=0
	set -f
	for _kv in $1; do
		_ln="${_kv%=*}"
		_led_dummy "$_ln" && continue
		[ -e "$LEDS_DIR/$_ln/brightness" ] || continue
		_led_detach "$_ln"; _any=1
	done
	set +f
	[ "$_any" = 1 ] || return 0
	uci -q commit system
	# Direct UCI commits here do not emit LuCI's config.change event.
	if /etc/init.d/5gmodem-leds enabled 2>/dev/null; then
		/etc/init.d/5gmodem-leds reload >/dev/null 2>&1
	fi
	/etc/init.d/led reload 2>/dev/null
	_sync_leds_all
	return 0
}

case "$1" in
detect)
	_jf() { printf '%s' "$(uci -q get "$CFG.$1.$2" 2>/dev/null)" | _json_esc; }
	printf '{'
	_ext_detect
	printf '"buttons":['
	_f=1
	_dts_buttons | _ext_buttons | sort -u | while IFS='	' read -r _name _label _type; do
		[ -n "$_name" ] || continue
		[ -n "$_type" ] || _type=button
		_def=0; _is_system "$_name" && _def=1
		_s=$(_sid "$_name")
		[ "$_f" = 1 ] || printf ','
		_f=0
		printf '{"name":"%s","label":"%s","type":"%s","default":%d,"btntype":"%s","debounce":"%s"' \
			"$_name" "$(printf '%s' "$_label" | _json_esc)" "$_type" "$_def" \
			"$(_jf "$_s" btntype)" "$(_jf "$_s" debounce)"
		for _st in $_STATES; do
			printf ',"ct_%s":"%s","cmd_%s":"%s","svc_%s":"%s"' \
				"$_st" "$(_jf "$_s" "ct_$_st")" \
				"$_st" "$(_jf "$_s" "$_st")" \
				"$_st" "$(_jf "$_s" "svc_$_st")"
			printf ',"leds_%s":"%s","ledson_%s":"%s","ledsoff_%s":"%s"' \
				"$_st" "$(_jf "$_s" "leds_$_st")" \
				"$_st" "$(_jf "$_s" "leds_on_$_st")" \
				"$_st" "$(_jf "$_s" "leds_off_$_st")"
		done
		printf '}'
	done
	printf ']}\n'
	;;
services)
	printf '{"services":['
	_f=1
	# no subshell per script: three forks for each of ~80 init scripts took over a second
	for _sv in /etc/init.d/*; do
		[ -f "$_sv" ] && [ -x "$_sv" ] || continue
		_n=${_sv##*/}
		case "$_n" in *[!A-Za-z0-9._+-]*|'') continue ;; esac
		[ "$_f" = 1 ] || printf ','
		_f=0
		printf '"%s"' "$_n"
	done
	printf ']}\n'
	;;
set)
	[ -n "$2" ] || { echo '{"error":"no button"}'; exit 0; }
	case "$3" in debounce|type_override|btntype) ;; ct_*|svc_*) _is_state "${3#*_}" ;; *) _is_state "$3" ;; esac \
		|| { echo '{"error":"bad field"}'; exit 0; }
	_s=$(_sid "$2")
	uci -q get "$CFG.$_s" >/dev/null 2>&1 || uci -q set "$CFG.$_s=button"
	uci -q set "$CFG.$_s.name=$2"
	if [ -z "$4" ]; then
		uci -q delete "$CFG.$_s.$3" 2>/dev/null
	else
		uci -q set "$CFG.$_s.$3=$4"
	fi
	uci -q commit "$CFG"
	echo '{"ok":1}'
	;;
del)
	[ -n "$2" ] || { echo '{"error":"no button"}'; exit 0; }
	uci -q delete "$CFG.$(_sid "$2")" 2>/dev/null
	uci -q commit "$CFG"
	echo '{"ok":1}'
	;;
leds)
	printf '{"leds":['
	_f=1
	for _d in "$LEDS_DIR"/*; do
		[ -d "$_d" ] || continue
		[ -e "$_d/brightness" ] || continue
		_n=$(basename "$_d")
		_led_dummy "$_n" && continue
		_b=$(cat "$_d/brightness" 2>/dev/null); case "$_b" in ''|*[!0-9]*) _b=0 ;; esac
		_on=0; [ "$_b" -gt 0 ] && _on=1
		[ "$_f" = 1 ] || printf ','
		_f=0
		printf '{"name":"%s","color":"%s","on":%d}' \
			"$(printf '%s' "$_n" | _json_esc)" "$(_led_color "$_n")" "$_on"
	done
	printf ']}\n'
	;;
setleds)
	[ -n "$2" ] || { echo '{"error":"no button"}'; exit 0; }
	case "$3" in on_*|off_*) _is_state "${3#*_}" ;; *) _is_state "$3" ;; esac \
		|| { echo '{"error":"bad action"}'; exit 0; }
	_s=$(_sid "$2")
	uci -q get "$CFG.$_s" >/dev/null 2>&1 || uci -q set "$CFG.$_s=button"
	uci -q set "$CFG.$_s.name=$2"
	if [ -z "$4" ]; then
		uci -q delete "$CFG.$_s.leds_$3" 2>/dev/null
	else
		uci -q set "$CFG.$_s.leds_$3=$4"
	fi
	uci -q commit "$CFG"
	_leds_take "$4"
	echo '{"ok":1}'
	;;
save)
	# whole card in one exec: save <button> field=value...; every field is checked before anything is written
	[ -n "$2" ] || { echo '{"error":"no button"}'; exit 0; }
	_bn="$2"; shift 2
	for _kv in "$@"; do
		case "$_kv" in *=*) ;; *) echo '{"error":"bad field"}'; exit 0 ;; esac
		_save_field "${_kv%%=*}" || { echo '{"error":"bad field"}'; exit 0; }
	done
	_s=$(_sid "$_bn")
	uci -q get "$CFG.$_s" >/dev/null 2>&1 || uci -q set "$CFG.$_s=button"
	uci -q set "$CFG.$_s.name=$_bn"
	_sv_leds=""
	for _kv in "$@"; do
		_k="${_kv%%=*}"; _v="${_kv#*=}"
		if [ -z "$_v" ]; then
			uci -q delete "$CFG.$_s.$_k" 2>/dev/null
		else
			uci -q set "$CFG.$_s.$_k=$_v"
			case "$_k" in leds_*) _sv_leds="$_sv_leds $_v" ;; esac
		fi
	done
	uci -q commit "$CFG"
	# one LED detach + led reload for all states, after the commit so the sync sees the new bindings
	_leds_take "${_sv_leds# }"
	echo '{"ok":1}'
	;;
applyleds)
	_apply_leds "$2"
	echo '{"ok":1}'
	;;
run)
	[ -n "$2" ] || exit 0
	_is_state "$3" && _ext_run "$2" "$3" || exit 0
	_s=$(_sid "$2")
	_st="$3"
	_ct=$(uci -q get "$CFG.$_s.ct_$_st")

	_dbc=$(uci -q get "$CFG.$_s.debounce")
	case "$_dbc" in ''|*[!0-9]*) _dbc=0 ;; esac
	if [ "$_dbc" -gt 0 ]; then
		_m="/tmp/5gmodem/btndbc_${_s}_$_st"
		_now=$(cut -d. -f1 /proc/uptime 2>/dev/null); case "$_now" in ''|*[!0-9]*) _now=0 ;; esac
		_last=$(cat "$_m" 2>/dev/null); case "$_last" in ''|*[!0-9]*) _last=0 ;; esac
		[ "$_last" -gt 0 ] && [ "$((_now - _last))" -lt "$_dbc" ] && exit 0
	fi

	_cmd=$(uci -q get "$CFG.$_s.$_st")
	[ -n "$_cmd" ] && ! cmd_allowed "$_cmd" && _cmd=''

	if [ "$_ct" = "conditional" ]; then
		[ "$_dbc" -gt 0 ] && echo "$_now" > "$_m" 2>/dev/null
		_cond "$_cmd"
		case $? in
			0) _apply_leds "$(uci -q get "$CFG.$_s.leds_off_$_st")" ;;
			1) _apply_leds "$(uci -q get "$CFG.$_s.leds_on_$_st")" ;;
		esac
		[ -n "$_cmd" ] && BUTTON="$2" ACTION="$_st" SEEN="$4" sh -c "$_cmd"
		exit 0
	fi

	_leds=$(uci -q get "$CFG.$_s.leds_$_st")
	[ -n "$_cmd$_leds" ] || exit 0
	[ "$_dbc" -gt 0 ] && echo "$_now" > "$_m" 2>/dev/null
	[ -n "$_leds" ] && _apply_leds "$_leds"
	[ -n "$_cmd" ] && BUTTON="$2" ACTION="$_st" SEEN="$4" sh -c "$_cmd"
	;;
syncleds)
	_sync_leds_all
	;;
svc)
	[ -n "$3" ] || { echo "usage: svc <toggle|start|stop|restart> <service>"; exit 1; }
	[ -x "/etc/init.d/$3" ] || { echo "no such service: $3"; exit 1; }
	case "$2" in
		toggle)
			if _svc_running "$3"; then /etc/init.d/"$3" stop; /etc/init.d/"$3" disable
			else /etc/init.d/"$3" enable; /etc/init.d/"$3" start; fi ;;
		start)   /etc/init.d/"$3" enable;  /etc/init.d/"$3" start ;;
		stop)    /etc/init.d/"$3" stop;    /etc/init.d/"$3" disable ;;
		restart) /etc/init.d/"$3" restart ;;
		*) echo "usage: svc <toggle|start|stop|restart> <service>"; exit 1 ;;
	esac
	;;
*)
	_ext_cmd "$@" || echo '{"error":"usage: detect|set|run"}'
	;;
esac
