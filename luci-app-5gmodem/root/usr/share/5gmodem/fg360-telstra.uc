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

// CPIN may return only an error while the slot is empty. A busy client
// or a failed MIPC request must not be interpreted as physical removal.
if (!sim && ARGV[4] == '1') {
	let probe = fs.popen('TELSTRA_WAIT=2 telstra-cli --show_sim_status 2>/dev/null', 'r');
	if (probe) {
		let state = trim(probe.read('all') || '');
		if (probe.close() == 0) {
			if (state == 'MIPC_SIM_STATUS_NOT_INSERT') out.sim_state = 'absent';
			if (state == 'MIPC_SIM_STATUS_SIM_PIN' || state == 'MIPC_SIM_STATUS_SIM_PUK')
				out.sim_state = 'locked';
			if (state == 'MIPC_SIM_STATUS_COMPLETE_READY' || state == 'MIPC_SIM_STATUS_READY')
				out.sim_state = 'ready';
		}
	}
}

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
let temps = [], readings = s.temps || {};
// Some Telstra images expose modem zones only through Linux thermal sysfs.
for (let path in fs.glob('/sys/class/thermal/thermal_zone*') || []) {
	let key = trim(fs.readfile(path + '/type') || '');
	if (key == 'pmic_temp') key = 'pmic';
	if (!match(key, /^(md_4g|md_5g|md_3g|md_rf|rf_ntc|pmic|pmic_vcore|pmic_vproc|pmic_vgpu)$/) || readings[key] != null) continue;
	let raw = trim(fs.readfile(path + '/temp') || '');
	if (match(raw, /^-?[0-9]+$/) && number(int(raw), -40000, 125000))
		readings[key] = int(raw) / 1000.0;
}
for (let key in ['md_4g','md_5g','md_3g','md_rf','ltepa_ntc','nrpa_ntc','rf_ntc','soc_max','pmic','pmic_vcore','pmic_vproc','pmic_vgpu']) {
	let t = readings[key];
	if (!number(t, -60, 160)) continue;
	if (type(t) == 'double') t = sprintf('%.1f', t);
	push(temps, key + '=' + t);
	if (key == 'soc_max') out.soc_temp = '' + t;
}
let preferred = (s.nr || n.act == 11) ? 'md_5g' : (n.act == 2 ? 'md_3g' : 'md_4g');
for (let key in [preferred, 'md_rf']) {
	if (!number(readings[key], -60, 160)) continue;
	out.mtemp = sprintf('%.1f &deg;C', readings[key]);
	break;
}
if (length(temps)) out.temps = join(' ', temps);
let extra = '';
if (ARGV[4] == '1') {
	let pipe = fs.popen('LD_LIBRARY_PATH=/opt/telstra/lib exec /usr/share/5gmodem/fg360-mipc metrics', 'r');
	if (pipe) {
		let raw = pipe.read('all');
		// exec exposes SIGALRM directly. Only complete, OK-terminated
		// replies are usable when the metrics batch runs out of time.
		let status = pipe.close();
		if (raw && (status == 0 || status == -14)) extra = raw;
	}
}
if (out.sim_state == 'absent' || out.sim_state == 'locked') {
	if (out.sim_state == 'absent') out.registration = 'SIM not inserted';
	let id = match(replace(extra, /\r/g, ''), /### AT\+CGSN\n+([0-9]{15})\n+OK(\n|$)/);
	if (id) out.imei = id[1];
	print(out);
	exit(0);
}
if (ARGV[0] && w.device == ARGV[0] && match(w.device, /^ccmni[0-9]+$/)) {
	out.netdev = w.device;
	for (let key in ['rx','tx']) {
		let raw = w[key + '_bytes'];
		if (number(raw, 0, 1e18)) {
			out[key] = bytes(raw);
			out[key + '_bytes'] = '' + raw;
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

// COPS can report UTRAN, HSDPA, HSUPA or HSPA while rpcd still
// carries cached LTE data. Those cells cannot be the serving anchor.
let umts = n.act == 2 || n.act == 4 || n.act == 5 || n.act == 6;
let lte = umts ? {} : (s.lte || {}), nr = umts ? null : s.nr;
// AcT 13 can persist with only an LTE anchor. Require a serving NR
// measurement or a matching MIPC carrier report before advertising NSA.
if (nr && !number(nr.rsrp, -160, -1) && !band(nr, true) &&
    !number(nr.arfcn ?? nr.earfcn, 1, 3279165)) nr = null;
let sa = nr && !number(lte.rsrp, -160, -1) && n.act == 11;
let main = sa ? nr : lte;
let mode = sa ? '5G SA' : nr ? '5G NSA' :
	(lte.carriers > 1 ? 'LTE-A' : (n.act == 7 || n.act == 13 || lte.rsrp != null ? 'LTE' : umts ? '3G' : ''));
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
// Merge optional MIPC observations only when they describe the same serving
// cell as rpcd. Never forward raw modem replies or stale SIM identifiers.
function extend(raw) {
	let fields = {};
	for (let block in split(replace(raw, /\r/g, ''), '### AT+')) {
		let lines = split(trim(block), '\n');
		let name = shift(lines);
		if (pop(lines) == 'OK') fields[name] = trim(join('\n', lines));
	}
	if (match(fields.CGSN || '', /^[0-9]{15}$/)) out.imei = fields.CGSN;
	if (out.sim_state != 'ready') return;
	if (match(fields.CIMI || '', /^[0-9]{14,16}$/)) out.imsi = fields.CIMI;
	let iccid = match(fields.ICCID || '', /^\+ICCID: *"?([0-9]{18,22})[fF]*"?$/);
	if (iccid) out.iccid = iccid[1];
	let phone = match(fields.CNUM || '', /^\+CNUM: *"[^"]*","(\+?[0-9]{5,16})",/);
	if (phone) out.phone = phone[1];
	if (out.registration != '1' && out.registration != '5') return;
	let ims = match(fields['CIREG?'] || '', /^\+CIREG: *[0-9]+,([01])\b/);
	if (ims) out.ims_registration = ims[1];
	for (let id in [1,2]) {
		let qos = match(fields['C5GQOSRDP=' + id] || '', /^\+C5GQOSRDP: *([0-9,]+)/);
		if (!qos) continue;
		let v = split(qos[1], ',');
		if (v[1] == '5' || !(int(v[6]) > 0 && int(v[7]) > 0)) continue;
		out.qos_5qi = v[1];
		out.ambrdl = sprintf('%.1f', int(v[6])/1024.0);
		out.ambrul = sprintf('%.1f', int(v[7])/1024.0);
		break;
	}
	let cell = match(fields.ECELL || '', /\+ECELL: *([0-9]+),(.+)/);
	let anchor = sa ? 'NR' : 'LTE';
	if (cell && out.earfcn && out.pci) {
		let a = split(replace(cell[2], /"/g, ''), ',');
		for (let i = 0; i+14 < length(a); i += 15) {
			if (a[i+5] != out.pci || a[i+14] != out.earfcn ||
			    (sa ? a[i] != '11' : (a[i] != '7' && a[i] != '13'))) continue;
			if (!match(a[i+1], /^[0-9a-fA-F]{1,9}$/) || !match(a[i+2], /^[0-9a-fA-F]{1,6}$/) ||
			    match(a[i+1], /^[fF]+$/) || match(a[i+2], /^[fF]+$/)) continue;
			out.cid_hex = uc(a[i+1]);
			out.cid_dec = '' + int(out.cid_hex,16);
			out.tac_h = out.tac_hex = uc(a[i+2]);
			out.tac_d = out.tac_dec = '' + int(out.tac_hex,16);
			if (!sa) out.enbid = '' + (int(out.cid_dec) >> 8);
			// FG360 ECELL uses 15 fields per cell. Field 11 of the first
			// LTE record matches MIPC GET_BASE_STATIONS serving-cell TA.
			// One LTE step (16 Ts round trip) is about 78 m one way.
			if (i == 0 && !sa && (n.act == 7 || n.act == 13) &&
			    length(a) == int(cell[1]) * 15 && int(out.cid_dec) > 0 &&
			    int(out.cid_dec) < 0xfffffff && match(a[10], /^[0-9]{1,4}$/)) {
				let ta = int(a[10], 10);
				if (ta > 0 && ta <= 1282) out.bs_distance = '' + int(ta * 78.125 + 0.5);
			}
			break;
		}
	}
	let carriers = [], matched = false, secondaryNR = null;
	let mods = ['BPSK','QPSK','16QAM','64QAM','256QAM','1024QAM'];
	function upload(c, k) {
		for (let key in ['ulbw','ulmimo','ulmod'])
			if (c[key]) out[k+key] = c[key];
	}
	for (let line in split(fields['EDMFAPP=6,4'] || '', '\n')) {
		let m = match(line, /^\+EDMFAPP: *6,4,"(LTE|NR) (PCC|SCC [0-9]+)",([0-9,-]+)$/);
		if (!m) continue;
		let row = split(m[3], ','), pcc = m[2] == 'PCC', is5 = m[1] == 'NR';
		let off = pcc ? 0 : 2;
		if (length(row) < off+8 || !match(row[off], /^[1-9][0-9]{0,2}$/) ||
		    !match(row[off+1], /^[0-9]{1,4}$/) || !match(row[off+2], /^[0-9]{1,7}$/)) continue;
		let widths = (is5 ? [5,10,15,20,25,30,40,50,60,80,90,100,200,400] : [1.4,3,5,10,15,20]);
		let bw = match(row[off+3], /^[0-9]+$/) ? widths[int(row[off+3])] : null;
		let layers = int(row[off+5]);
		let c = { band:(is5 ? 'n':'B') + row[off], pci:row[off+1], earfcn:row[off+2],
			width:bw, ul:!pcc && row[1]=='1', role:m[1]+' '+m[2] };
		if (layers >= 1 && layers <= 8) {
			c.mimo = '' + layers;
			if (match(row[off+7], /^[0-5]$/)) c.mod = mods[int(row[off+7])];
		}
		if (pcc || c.ul) {
			let w = match(row[off+4], /^[0-9]+$/) ? widths[int(row[off+4])] : null;
			if (w) c.ulbw = w + ' MHz';
			if (match(row[off+6], /^[1-8]$/)) {
				c.ulmimo = row[off+6];
				if (match(row[off+8] || '', /^[0-5]$/)) c.ulmod = mods[int(row[off+8])];
			}
		}
		if (pcc && m[1] == anchor) {
			if (out.earfcn != c.earfcn || out.pci != c.pci || primary != c.band) return;
			matched = true;
			upload(c, 'p');
			if (c.mimo) out.ri = out.pmimo = c.mimo;
			if (c.mod) out.pmod = c.mod;
			if (bw) {
				out.bandwidth = bw + ' MHz';
				out.pband = primary + ' @ ' + out.bandwidth;
			}
		} else if (pcc && is5 && !nr && n.act == 13 && int(c.earfcn) > 0 &&
		           int(c.earfcn) <= 3279165 && int(c.pci) <= 1007 && bw) {
			secondaryNR = c;
		} else if (pcc && is5 && nr && !sa && out.s1band == c.band &&
		           out.s1earfcn == c.earfcn && (nr.pci == null || nr.pci == c.pci)) {
			secondaryNR = c;
		} else if (!pcc && (is5 ? (nr || n.act == 13) : !sa)) push(carriers,c);
	}
	if (!matched) return;
	let chains = {};
	for (let line in split(fields['EDMFAPP=6,9'] || '', '\n')) {
		let m = match(line, /^\+EDMFAPP: *6,9,"((LTE|NR) (PCC|SCC [0-9]+)) RX([0-3])",(-[0-9]+)$/);
		if (!m || int(m[5]) <= -160 || int(m[5]) >= 0) continue;
		if (!chains[m[1]]) chains[m[1]] = [];
		push(chains[m[1]], (int(m[4])+1)+':'+m[5]+':');
	}
	let ports = chains[anchor+' PCC'] || [];
	if (length(ports)) out.antports = join(' ',ports);
	if (length(ports)==2 || length(ports)==4) out.rxdiv = length(ports)+'rx';
	let signals = {}, rssis = {};
	for (let line in split(fields['EDMFAPP=6,10'] || '', '\n')) {
		let m = match(line, /^\+EDMFAPP: *6,10,"(LTE SCC [0-9]+)",[0-9]+,[0-9]+,([0-9]+),([0-9]+),([0-9]+),/);
		if (m) signals[m[1]] = [int(m[2]),int(m[3]),int(m[4])];
		let r = match(line, /^\+EDMFAPP: *6,10,"(LTE SCC [0-9]+)",[0-9,]+,(-[0-9]+)$/);
		if (r && int(r[2]) > -140 && int(r[2]) < 0) rssis[r[1]] = r[2];
		let n = match(line, /^\+EDMFAPP: *6,10,"(NR SCC [0-9]+)",([0-9,-]+)$/);
		if (n) {
			let v = split(n[2], ',');
			if (length(v) >= 11 && match(v[3], /^[0-9]+$/) && match(v[4], /^[0-9]+$/) && match(v[10], /^[0-9]+$/))
				signals[n[1]] = [int(v[3]),int(v[4]),int(v[10])];
		}
	}
	if (secondaryNR && !nr) {
		nr = secondaryNR;
		mode = '5G NSA';
		out.s1band = nr.band;
		out.s1earfcn = nr.earfcn;
		out.s1state = 'activated';
		push(bands, nr.band);
		out.ca_active_count = length(bands);
		out.mode = mode + ' | ' + join(' + ', bands);
	}
	if (secondaryNR) {
		let c = secondaryNR;
		out.s1pci = c.pci;
		if (c.width) out.s1band += ' @ '+c.width+' MHz';
		if (c.mimo) out.s1mimo = c.mimo;
		if (c.mod) out.s1mod = c.mod;
		if (chains[c.role]) out.s1antports = join(' ', chains[c.role]);
		upload(c, 's1');
	}
	let ul = [primary], idx = nr && !sa ? 1 : 0;
	for (let c in carriers) {
		if (idx >= 4) break;
		if (!sa && substr(c.role,0,2) == 'NR' && !secondaryNR) continue;
		let k = 's' + (++idx);
		out[k+'band'] = c.band + (c.width ? ' @ '+c.width+' MHz' : '');
		out[k+'state'] = 'activated';
		out[k+'pci'] = c.pci;
		out[k+'earfcn'] = c.earfcn;
		let sig = signals[c.role];
		if (rssis[c.role]) out[k+'rssi'] = rssis[c.role];
		if (sig && substr(c.role,0,2) == 'NR') {
			if (sig[0] <= 127) out[k+'rsrp'] = '' + (sig[0]-156);
			if (sig[1] <= 127) out[k+'rsrq'] = '' + (sig[1]*0.5-43);
			if (sig[2] <= 127) out[k+'sinr'] = '' + (sig[2]*0.5-23);
		} else if (sig) {
			if (sig[0] <= 97) out[k+'rsrp'] = '' + (sig[0]-140);
			if (sig[1] <= 34) out[k+'rsrq'] = '' + (sig[1]*0.5-19.5);
			if (sig[2] <= 127) out[k+'sinr'] = '' + (sig[2]*0.5-23);
		}
		if (c.mimo) out[k+'mimo'] = c.mimo;
		if (c.mod) out[k+'mod'] = c.mod;
		if (chains[c.role]) out[k+'antports'] = join(' ', chains[c.role]);
		upload(c,k);
		if (c.ul) push(ul,c.band);
		push(bands,c.band);
	}
	if (length(ul)>1) out.ulcc = join('+',ul);
	if (idx > (nr && !sa ? 1 : 0)) {
		out.ca_active_count = length(bands);
		out.mode = (!nr && !sa ? 'LTE-A' : mode) + ' | ' + join(' + ',bands);
	}
}
if (fs.access('/usr/sbin/telstra-power', 'x') && fs.access('/usr/libexec/telstra/telstra-power', 'x'))
	out.can_restart = true;
if (extra) extend(extra);
// netifd may retain a lease after the modem has dropped its PDP context.
// Check each family separately. A failed ip invocation is not evidence of loss.
function liveAddresses(dev) {
	let pipe = fs.popen('ip -o addr show dev ' + dev + ' scope global 2>/dev/null', 'r');
	if (!pipe) return null;
	let data = pipe.read('all') || '';
	if (pipe.close() != 0) return null;
	let live = {};
	for (let line in split(data, '\n')) {
		if (match(line, / (tentative|dadfailed)( |$)/)) continue;
		let m = match(line, / inet6? ([0-9a-fA-F.:]+)\//);
		if (m) live[m[1]] = true;
	}
	return live;
}

// A quick swap can skip the ABSENT poll and even reuse the same address.
// Bound uptime by the first observation of this SIM until netifd redials.
function sessionAge(t) {
	if (!ARGV[6] || !match(ARGV[7] || '', /^[0-9]+$/)) return t;
	let old;
	try { old = json(fs.readfile(ARGV[6]) || '{}'); } catch (e) { return t; }
	if (old?.protocol != 'telstra') return t;
	let now = int(ARGV[7]), since = old.sim_since;
	let changed = old.sim_state == 'absent' || old.sim_state == 'locked' ||
		(old.iccid && out.iccid && old.iccid != out.iccid) ||
		(old.imsi && out.imsi && old.imsi != out.imsi);
	if (changed) since = now;
	if (number(since, 0, now) && t > now - since) {
		out.sim_since = since;
		return now - since;
	}
	return t;
}
let age = number(w.uptime, 0, 4294967295) ? sessionAge(w.uptime) : null;
if (out.netdev && w.up && ARGV[5] != '0') {
	let live = ARGV[6] ? liveAddresses(out.netdev) : null;
	if (w.ipv4 && (live == null || live[w.ipv4])) out.ipaddr = w.ipv4;
	if (match(ARGV[2] || '', /^[23][a-fA-F0-9:]+$/) && (live == null || live[ARGV[2]]))
		out.ipaddr6 = ARGV[2];
	if (live == null || length(live)) {
		out.conn_status = 'connected';
		if (age != null) {
			let t = age;
			out.conn_time_sec = '' + t;
			out.conn_time = sprintf('%dd, %02d:%02d:%02d', t/86400, t/3600%24, t/60%60, t%60);
		}
	}
}
print(out, '\n');
