# Signal percentage shared by OpenWrt and desktop Linux.
function isnum(v) { return (v ~ /^-?[0-9]+(\.[0-9]+)?$/) }
function pctof(v, t0, t1, t2, t3,   l, lo, hi, f) {
	if      (v >= t3) { l = 4; lo = t3; hi = t3 + (t3 - t2) }
	else if (v >= t2) { l = 3; lo = t2; hi = t3 }
	else if (v >= t1) { l = 2; lo = t1; hi = t2 }
	else if (v >= t0) { l = 1; lo = t0; hi = t1 }
	else              { l = 0; lo = t0 - (t1 - t0); hi = t0 }
	f = (v - lo) / (hi - lo)
	if (f < 0) f = 0
	if (f > 1) f = 1
	return l * 20 + f * 20
}
function take(v, t0, t1, t2, t3,   p) {
	if (!isnum(v)) return
	p = pctof(v + 0, t0, t1, t2, t3)
	if (p < 1) p = 1
	if (best < 0 || p < best) best = p
}
BEGIN {
	best = -1
	m = tolower(mode)
	if      (m ~ /nsa/)                  rat = "lte"
	else if (m ~ /5g|nr/)                rat = "nr"
	else if (m ~ /lte|4g/)               rat = "lte"
	else if (m ~ /umts|hspa|wcdma|3g/)   rat = "umts"
	else if (m ~ /gsm|edge|gprs|2g/)     rat = "gsm"
	else                                 rat = "lte"
	if (sinr + 0 == 0 && isnum(rsrq) && rsrq + 0 >= -14) sinr = ""
	if (rat == "nr") {
		take(rsrp, -110, -90, -80, -65)
		take(rsrq,  -31, -19, -17, -14)
		take(sinr,   -5,   5,  15,  30)
	} else if (rat == "umts") {
		take(rscp, -115, -105, -95, -85)
		take(ecio,  -24,  -14,  -6,   1)
		if (best < 0) take(rssi, -107, -103, -97, -89)
	} else if (rat == "gsm") {
		take(rssi, -107, -103, -97, -89)
	} else {
		take(rsrp, -128, -118, -108, -98)
		take(rsrq,  -20,  -17,  -14, -11)
		take(sinr,   -3,    1,    5,  13)
	}
	if (best >= 0) printf "%d", best + 0.5
}
