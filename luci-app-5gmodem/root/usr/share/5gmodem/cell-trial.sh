#!/bin/sh
# Shared by netifd and the Linux adapter. A trial owns only settings it
# changed itself. Do not clear manual locks or write over a new band mask.
umask 077
export LC_ALL=C
set -f
base=${0%/*}
host=$1
shift
case "$host" in
 linux) exec 3>&1 4<&0; dir=$PWD ;;
 openwrt)
	path=$1
	shift
	case "$path" in ''|*[!0-9A-Za-z._:-]*|.*) exit 1 ;; esac
	dir="/tmp/5gmodem/trial-$path"
	mkdir -p "$dir" || exit 1
	. "$base/lib.sh"
	key=$(snap_key "$path")
	sec=$(secname "$path")
	;;
 *) exit 1 ;;
esac
cd "$dir" || exit 1

rpc() {
	local answer data iface net current age stamp idx report active others
	if [ "$host" = linux ]; then
		if [ "$1" = apply ]; then
			if [ "$2" = off ]; then set -- "$@" expected $owned; else set -- "$@" expected off; fi
		fi
		printf '%s\n' "$*" >&3
		IFS= read -r answer <&4 || exit 1
		case "$answer" in ok:*) echo "${answer#ok:}" ;; *) return 1 ;; esac
		return
	fi
	# Keep snapshots flowing while the browser is closed, including recovery.
	if [ -x "$base/5gmodem.sh" ]; then
		SW_BG=1 "$base/5gmodem.sh" cached 5 "for=$path" >/dev/null 2>&1
	fi
	data="/tmp/5gmodem/metrics_$key.json"
	stamp=$(cat "/tmp/5gmodem/metrics_$key.stamp") || return 1
	case "$stamp" in ''|*[!0-9]*) return 1 ;; esac
	age=$(( $(uptime_s) - stamp ))
	[ "$age" -ge 0 ] && [ "$age" -lt 30 ] || return 1
	current=$(jsonfilter -i "$data" -e '@.imei')
	case "$current" in ''|*[!0-9]*) return 1 ;; esac
	[ "${#current}" -ge 14 ] || return 1
	if [ "$path" = ccci ]; then
		fg360_native "$path" && [ "$(jsonfilter -i "$data" -e '@.backend')" = fg360 ] || return 1
	else
		[ "$current" = "$(uci -q get "5gmodem.$sec.imei")" ] || return 1
	fi
	if [ "$1" = identity ]; then echo "$current"; return; fi
	[ "$current" = "$identity" ] || return 1
	case "$path:$1" in
		ccci:*) ;;
		*:apply|*:mask|*:bands)
			active=$(modem_generation "$path") || return 1
			[ -n "$active" ] && [ "$active" = "$(jsonfilter -i "$data" -e '@.device_generation')" ] || return 1
			if [ "$(uci -q get "network.$(uci -q get "5gmodem.$sec.network").proto")" = modemmanager ]; then
				idx=$("$base/modemswitch.sh" mmindex "$path") || return 1
				[ -n "$idx" ] && report=$(mmcli -m "$idx" -K) || return 1
				[ "$(echo "$report" | awk '$1=="modem.generic.equipment-identifier" {print $NF}')" = "$identity" ] || return 1
				if [ "$1" != apply ]; then
					active=$(echo "$report" | awk '/^modem.generic.current-bands.value\[/ {print $NF}')
					echo "$active" | grep -q '^eutran-[0-9]' || return 1
					if [ "$1" = bands ]; then
						echo "$active" | sed -n 's/^eutran-//p' | sort -n | xargs
					else
						others=$(echo "$active" | grep -v '^eutran-' | tr '\n' '|')
						shift
						for n in $*; do others="${others}eutran-$n|"; done
						"$base/bands.sh" mmsetbands "${others%|}" "$idx" "for=$path"
					fi
					return $?
				fi
			fi ;;
	esac
	case "$1" in
		sample)
			if [ "$path" = ccci ]; then iface=$(fg360_native_iface); else iface=$(uci -q get "5gmodem.$sec.network"); fi
			net=$(ifstatus "$iface" 2>/dev/null | jsonfilter -e '@.l3_device')
			for field in registration earfcn pci rsrp sinr; do
				answer=$(jsonfilter -i "$data" -e "@.$field")
				printf '%s ' "${answer:--}"
			done
			echo "${net:--} $stamp" ;;
		lock) "$base/bands.sh" getcelllock "for=$path" ;;
		apply) shift; CELL_TRIAL_EXPECTED="$owned" "$base/bands.sh" setcelllock "$@" "for=$path" >/dev/null ;;
		bands) "$base/bands.sh" getbands "for=$path" ;;
		mask) shift; "$base/bands.sh" setbands "$*" "for=$path" >/dev/null ;;
		*) return 1 ;;
	esac
}

state() { echo "$1" >state.tmp && mv state.tmp state; }
cancelled() { [ -e cancel ]; }
now() { cut -d. -f1 /proc/uptime; }
pause() {
	local n=$1
	while [ "$n" -gt 0 ]; do
		[ "$restoring" = 1 ] || ! cancelled || return 1
		sleep 1
		n=$((n-1))
	done
}
sample() {
	local v
	v=$(rpc sample) || return 1
	set -- $v
	[ "$#" = 7 ] || return 1
	reg=$1 ear=$2 pci=$3 rp=$4 sinr=$5 dev=$6 stamp=$7
	case "$ear:$pci:$rp:$sinr:$stamp" in *[!0-9:.-]*) return 1 ;; esac
	case "$dev" in ''|*[!a-zA-Z0-9_.-]*|-*) dev=- ;; esac
}
on_target() {
	case "$reg" in 1|5) ;; *) return 1 ;; esac
	[ "$ear" = "$channel" ] && { [ "$cell" = - ] || [ "$pci" = "$cell" ]; }
}
ping_ms() {
	[ "$dev" != - ] || return
	ping -I "$dev" -c 2 -W 2 1.1.1.1 2>/dev/null |
		awk -F'time[=<]' 'NF>1 {s+=$2; n++} END {if(n) printf "%.1f",s/n}'
}
speed() {
	# No DNS-based interface fallback, no proxy, bounded payloads.
	curl -q -4 -fsS --noproxy '*' --interface "if!$dev" --connect-timeout 4 --max-time 10 \
		-o /dev/null "$@" 2>/dev/null | awk '$1~/^2[0-9][0-9]$/ && $2+0>0 {printf "%.2f",$2*8/1000000}'
}
record() {
	local latency down up held=$1
	if [ "$held" = yes ] && [ "$dev" != - ] && ! cancelled; then
		latency=$(ping_ms)
		if [ "$measure" = speed ] && ! cancelled && command -v curl >/dev/null; then
			down=$(speed --max-filesize 5000000 -w '%{http_code} %{speed_download}' 'https://speed.cloudflare.com/__down?bytes=5000000')
			up=$(dd if=/dev/zero bs=1000 count=1000 2>/dev/null | speed --data-binary @- -w '%{http_code} %{speed_upload}' https://speed.cloudflare.com/__up)
		fi
		sample && on_target || { held=no; latency=-; down=-; up=-; }
	fi
	printf '%s %s %s %s %s %s %s %s %s %s %s\n' "$channel" "$cell" "$held" "$ear" "$pci" "$rp" "$sinr" "${latency:--}" "${down:--}" "${up:--}" "$(date +%s)" >>rows
}
wait_lock() {
	local until value
	until=$(( $(now) + 150 ))
	while [ "$(now)" -lt "$until" ]; do
		pause 5 || return 1
		value=$(rpc lock) || continue
		[ "$value" = "$1" ] && return 0
	done
	return 1
}
mask() {
	local actual
	actual=$(rpc bands) || return 1
	actual=$(printf %s "$actual" | tr '\n' ' ')
	case "$actual" in ''|*[!0-9\ ]*) return 1 ;; esac
	echo "$actual" | grep -q '[0-9]' || return 1
	printf '%s\n' "$actual" | xargs
}
change_mask() {
	local value until
	rpc mask "$1" >/dev/null || return 1
	until=$(( $(now) + 120 ))
	while [ "$(now)" -lt "$until" ]; do
		pause 5 || return 1
		value=$(mask) && [ "$value" = "$1" ] && return 0
	done
	return 1
}
restore() {
	local actual until
	restoring=1
	state restoring
	[ -z "$owned$limited" ] || pause 10
	until=$(( $(now) + 150 ))
	while [ -n "$owned$limited" ]; do
		[ "$(now)" -lt "$until" ] || return 1
		actual=$(rpc lock) || { sleep 5; continue; }
		case "$actual" in
			off) owned= ;;
			""|Unsupported*|*busy*) sleep 5; continue ;;
			"$owned") rpc apply off >/dev/null && wait_lock off || return 1; owned= ;;
			*) return 1 ;;
		esac
		if [ -n "$limited" ]; then
			actual=$(mask) || { sleep 5; continue; }
			if [ "$actual" != "$original" ]; then
				[ "$actual" = "$limited" ] && change_mask "$original" || return 1
			fi
			limited=
		fi
	done
	restoring=0
}
trial() {
	local band stamp0 end
	channel=${1%:*}
	cell=${1#*:}
	band=$(awk -v n="$channel" '$1<=n && n<=$2 {print $3; exit}' "$base/lte-earfcn.tsv")
	[ -n "$band" ] && [ "$(rpc lock)" = off ] || return 1
	state applying
	if [ "$sync" = band ]; then
		original=$(mask) || return 1
		case " $original " in *" $band "*) ;; *) return 1 ;; esac
		if [ "$original" != "$band" ]; then
			limited=$band
			change_mask "$band" || return 1
		fi
	fi
	! cancelled || return 1
	owned="cell $channel $cell"
	[ "$cell" != - ] || owned="arfcn $channel"
	rpc apply $owned >/dev/null && wait_lock "$owned" || return 1
	state waiting
	stamp0=$(now)
	end=$(( $(now) + 90 ))
	while [ "$(now)" -lt "$end" ]; do
		pause 3 || return 1
		sample && [ "$stamp" -gt "$stamp0" ] && on_target && [ "$dev" != - ] || continue
		state measuring
		record yes
		return 0
	done
	if ! sample || [ "$stamp" -le "$stamp0" ]; then ear=- pci=- rp=- sinr=-; fi
	record no
}
finish() {
	trap - EXIT INT TERM
	if ! restore; then result=restore_failed; elif cancelled; then result=cancelled; fi
	state "$result"
	rm -f pid cancel
	rmdir running 2>/dev/null
}
run_trials() {
	trap finish EXIT
	trap 'exit 1' INT TERM
	read -r realpid rest </proc/self/stat
	echo "$realpid" >pid
	result=failed
	state preparing
	rm -f progress
	export CELL_TRIAL_OWNER=1
	: >rows
	identity=$(rpc identity) && [ -n "$identity" ] && sample || exit 1
	[ "$(rpc lock)" = off ] || exit 1
	if [ "$mode" = scan ]; then
		channel=$ear cell=$pci
		if on_target; then record yes; fi
	fi
	step=0
	for target in "$@"; do
		step=$((step+1))
		echo "$step/$#" >progress
		retries=0
		while ! cancelled; do
			trial "$target" || exit 1
			if [ "$mode" != scan ]; then
				state "$mode"
				failed=0
				while ! cancelled; do
					pause 30 || break
					[ "$mode" = soft ] || continue
					if sample && on_target && [ "$dev" != - ]; then failed=0; continue; fi
					[ "$failed" != 0 ] || failed=$(now)
					[ $(( $(now) - failed )) -lt 600 ] || break
				done
			fi
			restore || exit 1
			[ "$mode" != scan ] || break
			retries=$((retries+1))
			[ "$retries" -le 1 ] || exit 1
			state fallback
			pause 3600 || break
		done
	done
	result=done
}
action=$1
shift
case "$action" in
	status)
		if [ -f pid ] && ! kill -0 "$(cat pid)" 2>/dev/null; then
			state interrupted
			rm -f pid
			rmdir running 2>/dev/null
		fi
		cat state 2>/dev/null || echo idle
		cat progress rows 2>/dev/null || : ;;
	stop) touch cancel ;;
	scan|soft|hard)
		mode=$action measure=$1 sync=$2
		shift 2 || exit 1
		case "$measure:$sync" in ping:keep|speed:keep|ping:band|speed:band) ;; *) exit 1 ;; esac
		[ "$#" -gt 0 ] && [ "$#" -le 6 ] || exit 1
		[ "$mode" = scan ] || [ "$#" = 1 ] || exit 1
		for target do
			printf '%s\n' "$target" | grep -Eq '^(0|[1-9][0-9]{0,4}):(-|0|[1-9][0-9]{0,2})$' || exit 1
			[ "${target#*:}" = - ] || [ "${target#*:}" -le 503 ] || exit 1
		done
		mkdir running 2>/dev/null || exit 1
		[ "$host" = linux ] || rm -f cancel
		state preparing
		if [ "$host" = linux ]; then run_trials "$@"; else
			( run_trials "$@" ) </dev/null >/dev/null 2>&1 &
		fi ;;
	*) exit 1 ;;
esac
