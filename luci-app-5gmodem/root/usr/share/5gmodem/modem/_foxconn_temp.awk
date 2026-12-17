# DW5829e VF.001 can lose the decimal point in a cold TSENS reading.
# Keep the raw maximum for ambiguous reports, including a failed retry.
function absval(n) { return n < 0 ? -n : n }
/^[[:space:]]*(PA|TSENS|XO|MODEM)[A-Z_0-9]*:/ {
	sensor = $1; v = $2
	gsub(/[[:space:]]/, "", sensor)
	sub(/^[[:space:]]*/, "", v)
	sub(/[[:space:]]*C?[[:space:]]*$/, "", v)
	if (v ~ /^-?[0-9]+([.][0-9]+)?$/) values[sensor] = v
}
END {
	if (retry && (!("PA" in values) || !("TSENS" in values))) {
		max = first + 0
		seen = 1
	}
	if (affected && ("PA" in values) && ("TSENS" in values) && values["TSENS"] ~ /^[0-9][0-9]$/) {
		pa = values["PA"] + 0
		raw = values["TSENS"] + 0
		scaled = raw / 10
		delta = absval(scaled - pa)
		recent = previous ~ /^-?[0-9]+([.][0-9]+)?$/ && age >= 0 && age <= 60
		cold = recent && absval(previous - scaled) <= 3
		if (raw >= 50 && pa >= 0 && pa < 10 && delta <= 2)
			values["TSENS"] = scaled
		else if (raw >= 20 && pa >= -1 && pa <= 11 && delta <= 3.5 && cold &&
		         (raw >= 50 || (delta <= 2 && absval(previous - scaled) <= 1))) {
			if (!retry) {
				for (other in values)
					if (other != "TSENS" && values[other]+0 >= 20) hot = 1
				if (!hot) { print "retry", raw; exit }
			}
			if (retry && absval(raw - first) <= 5) values["TSENS"] = scaled
		}
	}
	for (sensor in values) {
		v = values[sensor] + 0
		if (!seen || v > max) { max = v; seen = 1 }
	}
	if (seen) print max
}
