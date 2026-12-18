'use strict';

// Translate rpcd telstra-cell status, without loading the stock Lua stack.
import * as fs from 'fs';
const root = sourcepath(0, true);
const s = json(fs.stdin.read('all'));
if (type(s?.network) != 'object' || type(s?.modem) != 'object' || type(s?.wan?.up) != 'bool')
	exit(1);
const w = s.wan, n = s.network, sim = s.modem.sim;
const out = {
	backend: 'fg360', protocol: 'telstra', iface_proto: 'telstra', iface: 'wan',
	path: 'ccci', modem: 'Fibocom FG360', onbus: '1', conn_time: '-',
	age: '0', waiting_sim: false, sim_state: sim == 'READY' ? 'ready' :
		match(sim || '', /^(ABSENT|(SIM )?NOT INSERTED)$/) ? 'absent' :
		match(sim || '', / (PIN|PUK)2?$/) ? 'locked' : 'unknown'
};

function number(v, lo, hi) {
	return (type(v) == 'int' || type(v) == 'double') && v >= lo && v <= hi;
}
function bytes(v) {
	for (let unit in ['B','KiB','MiB','GiB','TiB']) {
		if (v < 1024 || unit == 'TiB')
			return sprintf(unit == 'B' ? '%.0f %s' : '%.1f %s', v, unit);
		v /= 1024.0;
	}
}
function rows(file) {
	return split(fs.readfile(root + '/' + file) || '', '\n');
}
function band(cell, nr) {
	if (!nr && number(cell.earfcn ?? cell.arfcn, 0, 262143)) {
		let channel = cell.earfcn ?? cell.arfcn;
		for (let line in rows('lte-earfcn.tsv')) {
			let f = split(line, '\t');
			if (length(f) == 3 && channel >= int(f[0]) && channel <= int(f[1]))
				return 'B' + f[2];
		}
	}
	return match(cell.band || '', nr ? /^n[1-9][0-9]*$/ : /^B[1-9][0-9]*$/) ? cell.band : null;
}
function radio(dest, cell, nr, prefix) {
	let ch = cell.earfcn ?? cell.arfcn;
	if (number(ch, 0, nr ? 3279165 : 262143)) dest[prefix+'earfcn'] = '' + ch;
	if (number(cell.pci, 0, nr ? 1007 : 503)) dest[prefix+'pci'] = '' + cell.pci;
	for (let k in ['rsrp','rsrq','rssi','sinr'])
		if (number(cell[k], -160, k == 'sinr' ? 60 : (k == 'rsrq' ? 20 : -1)))
			dest[prefix+k] = '' + cell[k];
}
if (s.modem.firmware) out.firmware = s.modem.firmware;
if (s.modem.antenna == 'internal' || s.modem.antenna == 'external')
	out.antenna_mode = s.modem.antenna;
let temps = [];
for (let key in ['md_rf','ltepa_ntc','nrpa_ntc','soc_max']) {
	let t = s.temps?.[key];
	if (!number(t, -60, 160)) continue;
	push(temps, key + '=' + t);
	if (key == 'md_rf') out.mtemp = t + ' &deg;C';
	if (key == 'soc_max') out.soc_temp = '' + t;
}
if (length(temps)) out.temps = join(' ', temps);
if (out.sim_state == 'absent' || out.sim_state == 'locked') {
	if (out.sim_state == 'absent') out.registration = 'SIM not inserted';
	print(out);
	exit(0);
}
if (ARGV[0] && w.device == ARGV[0] && match(w.device, /^ccmni[0-9]+$/)) {
	out.netdev = w.device;
	if (number(w.rx_bytes, 0, 1e18)) out.rx = bytes(w.rx_bytes);
	if (number(w.tx_bytes, 0, 1e18)) out.tx = bytes(w.tx_bytes);
	if (w.up) {
		out.conn_status = 'connected';
		if (w.ipv4) out.ipaddr = w.ipv4;
		if (match(ARGV[2] || '', /^[23][a-fA-F0-9:]+$/)) out.ipaddr6 = ARGV[2];
		let t = w.uptime;
		if (number(t, 0, 4294967295)) {
			out.conn_time_sec = '' + t;
			out.conn_time = sprintf('%dd, %02d:%02d:%02d', t/86400, t/3600%24, t/60%60, t%60);
		}
	}
}
let reg = { 'home network':'1', roaming:'5', searching:'2', refused:'3', 'not registered':'0' };
if (type(n.registration) == 'string' && n.registration in reg) out.registration = reg[n.registration];
if (out.registration == '1' || out.registration == '5') out.roaming = out.registration == '5' ? '1' : '0';
if (n.operator) out.operator_name = n.operator;
let code = n.mccmnc || '';
if (match(code, /^[0-9]{5,6}$/)) {
	out.operator_mcc = substr(code, 0, 3);
	out.operator_mnc = substr(code, 3);
	if (!out.operator_name) {
		for (let row in rows('mccmnc.dat')) {
			if (index(row, code + ';') != 0) continue;
			out.operator_name = trim(split(row, ';')[2] || '');
			break;
		}
		if (!out.operator_name) out.operator_name = code;
	}
}
else if (!out.operator_name && code) out.operator_name = code;

let lte = s.lte || {}, nr = s.nr;
let sa = nr && !number(lte.rsrp, -160, -1) && n.act == 11;
let main = sa ? nr : lte;
let mode = sa ? '5G SA' : (nr || n.act == 13) ? '5G NSA' :
	(lte.carriers > 1 ? 'LTE-A' : (n.act == 7 || lte.rsrp != null ? 'LTE' : n.act == 2 ? '3G' : ''));
let bands = [];
radio(out, main, sa, '');
let primary = band(main, sa);
if (primary) {
	push(bands, primary);
	out.pband = primary;
	if (!sa && number(lte.bandwidths?.[0], 1, 20)) {
		out.bandwidth = lte.bandwidths[0] + ' MHz';
		out.pband += ' @ ' + out.bandwidth;
	}
}
if (nr && !sa) {
	radio(out, nr, true, 's1');
	let b = band(nr, true);
	if (b) {
		push(bands, b);
		out.s1band = b;
		out.s1state = 'activated';
	}
}
if (number(lte.carriers, 1, 16) && !sa)
	out.ca_active_count = lte.carriers + (nr ? 1 : 0);
else if (length(bands)) out.ca_active_count = length(bands);
if (mode) out.mode = mode + (length(bands) ? ' | ' + join(' + ', bands) : '');
if (match(ARGV[1] || '', /^([0-9]|[12][0-9]|3[01])$/)) {
	out.csq = ARGV[1];
	out.signal = '' + int(int(ARGV[1]) * 100 / 31);
}
let neighbors = [];
for (let c in s.cells || []) {
	let isnr = c.rat == '5G';
	if (!isnr && c.rat != '4G') continue;
	// rpcd also puts the NR anchor in cells. Its PCI is not identified.
	if (isnr && nr && c.arfcn == nr.arfcn && (nr.pci == null || nr.pci == c.pci)) continue;
	if (!isnr && c.arfcn == lte.earfcn && c.pci == lte.pci) continue;
	let entry = { rat: isnr ? 'NR' : 'LTE' };
	radio(entry, c, isnr, '');
	if (!entry.pci || !entry.earfcn) continue;
	let b = band(c, isnr);
	if (b) entry.band = b;
	push(neighbors, entry);
}
if (length(neighbors)) out.neighbors = neighbors;
if (match(ARGV[3] || '', /^(100|[1-9]?[0-9])$/)) out.signal = ARGV[3];
print(out, '\n');
