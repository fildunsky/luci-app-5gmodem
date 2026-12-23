# Shared FG360 response parsing and power-table updates.

payload() {
	sed -n "s/^+$1:[[:space:]]*//p" | head -1 | tr -d ' \t\r\n'
}

parse_lock() {
	local state="$1" rat="$2"
	printf '%s\n' "$state" | awk -F, -v rat="$rat" '
		$1 == "0" { print "off"; exit 0 }
		$1 == 1 && ($2 == 7 || $2 == 11) && $3 == 0 &&
		$4 ~ /^[0-9]+$/ && $5 ~ /^[0-9]+$/ {
			if ($2 == rat) print "cell", $4, $5
			else print "off"
			exit 0
		}
		$1 == 1 { print "off unlockable" }
	'
}

terminal_ok() {
	tr -d '\r' | awk 'NF { last = $0 } END { exit last !~ /^[[:space:]]*OK[[:space:]]*$/ }'
}

power_table() {
	LC_ALL=C awk -v group="$1" '
		{ gsub(/[[:space:]]/, "") }
		index($0, "+EFMAXPWR:" group ",") == 1 {
			found++
			v = substr($0, length("+EFMAXPWR:" group ",") + 1)
			if (v !~ /^\([0-9,]*\),\([-0-9,]*\)$/) { invalid = 1; next }
			v = substr(v, 2, length(v) - 2)
			split(v, pair, /\),\(/)
			if (pair[1] == "" && pair[2] == "") next
			n = split(pair[1], bands, ",")
			m = split(pair[2], powers, ",")
			if (n != m || n > 64) { invalid = 1; next }
			for (i = 1; i <= n; i++) {
				band = bands[i] + 0
				if (bands[i] !~ /^[0-9]+$/ || band < 1 || band > 1024 || seen[band]++ ||
				    powers[i] !~ /^-?[0-9]+$/ || powers[i] < -32768 || powers[i] > 32767) invalid = 1
			}
		}
		END {
			if (found != 1 || invalid) exit 1
			for (i = 1; i <= n; i++) print bands[i] + 0, powers[i] + 0
		}
	'
}

tx_power_json() {
	local reply lte nr wcdma active
	reply=$(at 'AT+EFMAXPWR?') || return 1
	lte=$(printf '%s\n' "$reply" | power_table 4) || return 1
	nr=$(printf '%s\n' "$reply" | power_table 7) || return 1
	wcdma=$(printf '%s\n' "$reply" | power_table 1) || return 1
	active=$(live_nr_bands)
	printf '{"current_nr_bands":[%s],"groups":{' "$(printf '%s\n' "$active" | awk 'NF { printf "%s%d", sep, $1; sep = "," }')"
	printf '"lte":[%s],"nr":[%s],"wcdma":[%s]}}\n' \
		"$(printf '%s\n' "$lte" | power_json_entries)" \
		"$(printf '%s\n' "$nr" | power_json_entries)" \
		"$(printf '%s\n' "$wcdma" | power_json_entries)"
}

power_json_entries() {
	LC_ALL=C awk 'NF { printf "%s{\"band\":%d,\"dbm\":%.3f}", sep, $1, $2/8; sep = "," }'
}

change_tx_power() {
	local band="$1" dbm="$2" reply current desired entries verify
	reply=$(at 'AT+EFMAXPWR?') || { echo 'TX power unavailable'; return 1; }
	current=$(printf '%s\n' "$reply" | power_table 7) || { echo 'Invalid NR power table'; return 1; }
	desired=$(printf '%s\n' "$current" | awk -v band="$band" -v power="$((dbm * 8))" '
		NF && $1 != band { print } END { print band, power }
	' | sort -n)
	entries=$(printf '%s\n' "$desired" | awk '
		{ bands = bands "," $1; powers = powers "," $2 }
		END { if (NR > 64) exit 1; print NR bands powers }
	') || { echo 'NR power table is full'; return 1; }
	if ! live_nr_bands | grep -qxF "$band"; then
		echo 'The NR band is not active'
		return 1
	fi
	[ "$desired" != "$(printf '%s\n' "$current" | sort -n)" ] || return 0
	at "AT+EFMAXPWR=7,$entries,1" >/dev/null || { echo 'TX power write rejected'; return 1; }
	reply=$(at 'AT+EFMAXPWR?') || { echo 'TX power readback unavailable'; return 1; }
	verify=$(printf '%s\n' "$reply" | power_table 7) || { echo 'Invalid NR power readback'; return 1; }
	[ "$desired" = "$(printf '%s\n' "$verify" | sort -n)" ] || { echo 'NR power readback mismatch'; return 1; }
}

valid_number() {
	case "$1" in ''|*[!0-9]*) return 1 ;; esac
	[ "${#1}" -le "${#2}" ] && [ "$1" -le "$2" ]
}

architecture() {
	case "$1" in
		3) echo sa ;;
		5) echo nsa ;;
		7) echo sa+nsa ;;
		*) return 1 ;;
	esac
}
