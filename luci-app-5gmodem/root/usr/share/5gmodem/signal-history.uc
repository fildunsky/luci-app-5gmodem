'use strict';
// A single compact record per published snapshot. Only numbers and band
// labels cross this boundary, never the rest of the modem response.
import * as fs from 'fs';
const j = json(fs.readfile(ARGV[0]));
if (type(j) != 'object' || j.error || +j.age >= 30 || j.onbus == '0')
	exit(0);

function number(v) {
	return v != null && match('' + v, /^-?[0-9]{1,9}(\.[0-9]{1,8})?$/) ? '' + v : '-';
}

let line = '', measured = false;
for (let i = 0; i <= 4; i++) {
	let p = i ? 's' + i : '';
	let band = match('' + (j[(p || 'p') + 'band'] || ''), /^([Bn][0-9]+|GSM [0-9]+)([ (@]|$)/);
	let channel = number(j[p + 'earfcn']);
	if (i && ((!band && channel == '-') || match(lc(j[p + 'state'] || ''), /deactiv|inactiv/)))
		continue;
	let values = [];
	for (let k in ['rsrp', 'rsrq', 'sinr', 'rssi'])
		push(values, number(j[p + k]));
	if (join(' ', values) != '- - - -')
		measured = true;
	else if (i)
		continue;
	push(values, number(j[p + 'pci']), channel, band ? band[1] : '-');
	line += (i ? '|' + i + ' ' : '') + join(' ', values);
}
// Keep the optional device sample after all carriers, including when
// only temperature or transfer counters are available.
function counter(key) {
	let raw = j[key + '_bytes'];
	if (raw != null && match('' + raw, /^[0-9]{1,20}$/)) return raw + 'B';
	let v = replace('' + (j[key] || ''), ' ', '');
	return match(v, /^[0-9]{1,20}(\.[0-9]{1,3})?[KMGT]?i?B$/) ? v : '-';
}
let t = match('' + (j.mtemp ?? ''), /^(-?[0-9]{1,3}(\.[0-9]{1,4})?)( |°|&deg;|$)/);
let rx = counter('rx'), tx = counter('tx');
if (t || rx != '-' || tx != '-')
	line += '|d ' + join(' ', [t ? t[1] : '-', rx, tx, number(j.conn_time_sec)]);
if (measured || t || rx != '-' || tx != '-')
	print(line);
