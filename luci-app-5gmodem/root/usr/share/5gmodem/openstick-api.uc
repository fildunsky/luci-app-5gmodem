'use strict';

import { measurements } from './usb-fields.uc';
import { stdin, writefile } from 'fs';

const modes = { auto: ['1', 'Auto'], '2g': ['8', '2G'], '3g': ['2', '3G'], '4g': ['4', '4G'] };
let action = ARGV[0], arg = ARGV[1], path = ARGV[2], iface = ARGV[3];
let netdev = ARGV[4], gateway = ARGV[5], ipaddr = ARGV[6], ipaddr6 = ARGV[7];
let paired = match(ARGV[8] || '', /^[0-9a-f]{4}:[0-9a-f]{4}$/);
let input = json(stdin);
function output(value) { printf('%J\n', value); }

function addTemperatures(info, sensors) {
	if (type(sensors) != 'array') return;
	let names = { 'Modem': 'modem', 'Модем': 'modem', 'Графика': 'gpu', 'GPU': 'gpu',
		'CPU cores 0-1': 'cpu0_1', 'CPU cores 2-3': 'cpu2_3', 'CPU': 'cpu',
		'Camera': 'camera', 'PA': 'pa', 'PMIC': 'pmic', 'Battery': 'bat',
		'Charger': 'charger', 'Board': 'board' };
	let values = {};
	for (let s in sensors) {
		if (type(s) != 'object' || type(s.name) != 'string') continue;
		let t = s.celsius;
		if ((type(t) != 'int' && type(t) != 'double') || t < -50 || t > 150) continue;
		let key = names[s.name];
		if (!key && match(s.name, /^(Ядра|CPU cores) (0(-|–)1|2(-|–)3)$/)) key = 'cpu';
		if (type(key) != 'string') continue;
		if (values[key] == null || t > values[key]) values[key] = t;
	}
	if (values.modem == null) return;
	info.mtemp = values.modem + ' &deg;C';
	info.temps = join(' ', map(keys(values), key => key + '=' + values[key]));
}

function addRadioDetails(info, q) {
	function valid(n, low, high) {
		return (type(n) == 'int' || type(n) == 'double') && n >= low && n <= high;
	}
	if (valid(q.txpower, -60, 40)) info.txpower = sprintf('%g dBm', q.txpower);
	if (valid(q.bandwidth, 1.4, 20) && index([1.4, 3, 5, 10, 15, 20], q.bandwidth) >= 0)
		info.bandwidth = sprintf('%g MHz', q.bandwidth);
	if (index(['off','2rx','4rx','noant'], q.rxdiv) >= 0) info.rxdiv = q.rxdiv;
	for (let k in ['maxdl','maxul','cqi','ri'])
		if (valid(q[k], 0, 99999)) info[k] = '' + q[k];
	if (type(q.rx_chains) != 'array') return;
	let ports = {};
	for (let c in slice(q.rx_chains, 0, 4)) {
		if (type(c) != 'object' || type(c.port) != 'int' || c.port < 1 || c.port > 4 ||
		    ports[c.port] || !valid(c.rsrp, -156, -20)) continue;
		let rssi = valid(c.rssi, -150, 0) && c.rssi < 0 ? sprintf('%g', c.rssi) : '';
		let rsrq = valid(c.rsrq, -50, 20) ? sprintf('%g', c.rsrq) : '';
		ports[c.port] = sprintf('%d:%g:%s:%s', c.port, c.rsrp, rsrq, rssi);
	}
	if (length(ports)) info.antports = join(' ', map(sort(keys(ports)), k => ports[k]));
}

function bandNums(arr, prefix) {
	let out = [];
	let re = prefix == 'eutran-' ? /^eutran-([1-9][0-9]*)$/ : /^utran-([1-9][0-9]*)$/;
	for (let b in arr) {
		let m = match(b, re);
		if (m && index(out, int(m[1])) < 0) push(out, int(m[1]));
	}
	return sort(out, (a, b) => a - b);
}

// The bridge writes a complete ModemManager mask. Only allow edits when
// the other radio's selection can be preserved and checked afterwards.
function bandState(modem) {
	if (!modem.present) return null;
	let sup = modem.supported_bands, cur = modem.current_bands;
	for (let list in [sup, cur]) {
		if (type(list) != 'array' || !length(list)) return null;
		for (let b in list) {
			if (type(b) != 'string' || !length(b) || b == 'unknown') return null;
			if (match(b, /^e?utran-/) && !match(b, /^e?utran-[1-9][0-9]{0,2}$/)) return null;
		}
	}
	if (index(sup, 'any') >= 0) return null;
	if (length(cur) == 1 && cur[0] == 'any') cur = sup;
	for (let b in cur) if (index(sup, b) < 0) return null;
	let state = {};
	for (let key in ['lte', '3g']) {
		let prefix = key == 'lte' ? 'eutran-' : 'utran-';
		let supported = bandNums(sup, prefix);
		if (!length(supported)) continue;
		let enabled = bandNums(cur, prefix);
		if (!length(enabled)) return null;
		state[key] = { supported, enabled };
	}
	return length(keys(state)) ? state : null;
}

function bandMask(state, requested) {
	let mask = {};
	for (let key in ['lte', '3g']) {
		let value = requested[key];
		if (!state[key]) {
			if (length(value)) exit(1);
			continue;
		}
		let sup = state[key].supported, bands = state[key].enabled;
		if (value == 'default') bands = sup;
		else if (length(value)) {
			bands = [];
			for (let n in split(value, ' ')) {
				if (!match(n, /^[1-9][0-9]*$/) || index(sup, int(n)) < 0) exit(1);
				if (index(bands, int(n)) < 0) push(bands, int(n));
			}
			sort(bands, (a, b) => a - b);
		}
		mask[key] = join(' ', bands);
	}
	return mask;
}

if (action == 'snapshot' || action == 'bands' || action == 'band-mask') {
	let modem = input?.modem;
	if (type(modem) != 'object' || type(modem.present) != 'bool') exit(1);
	let state = bandState(modem);
	if (action == 'band-mask') {
		if (!state) exit(1);
		// With no arguments this returns the actual mask for readback.
		output(bandMask(state, { lte: arg ?? '', '3g': path ?? '' }));
		exit(0);
	}
	let available = type(modem.available) == 'array'
		? filter(modem.available, mode => modes[mode] != null) : [];
	if (action == 'bands') {
		let out = {
			modem: 'AI OpenStick',
			currentmode: modes[modem.mode]?.[0] ?? '',
			modes: map(available, mode => ({ id: modes[mode][0], label: modes[mode][1] })),
			supported: map(state?.lte?.supported ?? [], b => ({ band: b })),
			enabled: state?.lte?.enabled ?? [],
			supported3g: map(state?.['3g']?.supported ?? [], b => ({ band: b })),
			enabled3g: state?.['3g']?.enabled ?? []
		};
		if (!state) out.nobandctl = 1;
		output(out);
	} else {
		let technology = lc(modem.technology ?? '');
		let mode = { gsm: 'GSM', gprs: 'GPRS', edge: 'EDGE', umts: 'WCDMA',
			hspa: 'HSPA', lte: 'LTE', '2g': 'GSM', '3g': 'WCDMA', '4g': 'LTE',
			'5g | 4g': '5G NSA' }[technology];
		let registered = modem.connected === true || modem.state == 'connected' ||
			modem.state == 'registered' || modem.registration == 'home' || modem.registration == 'roaming';
		let signal = modem.signal;
		let baseMode = mode ?? modem.technology ?? '-';
		let info = { backend: 'router', openstick: true, cell_trials: paired && modem.cell_trials === true, tether: 'router', tether_state: 'ready',
			modem: paired ? (modem.model || '5gmodem USB') : 'AI OpenStick',
			vidpid: paired ? ARGV[8] : '18d1:d001', protocol: 'rndis', iface_proto: 'dhcp', onbus: '1',
			path, iface, netdev, gateway, ipaddr,
			ipaddr6: (type(ipaddr6) == 'string' && length(ipaddr6)) ? ipaddr6 : '-',
			operator_name: type(modem.operator) == 'string' ? modem.operator : '',
			signal: (type(signal) == 'int' || type(signal) == 'double') && signal >= 0 && signal <= 100 ? '' + int(signal) : '-',
			mode: baseMode, registration: modem.registration == 'roaming' ? '5' : registered ? '1' : '0',
			hl_modes: length(available) || state || (paired && modem.native_controls === true) ? '1' : '0' };
		if (paired && modem.at_supported === true) info.usb_at = true;
		if (type(modem.imei) == 'string' && length(modem.imei)) info.imei = modem.imei;
		if (type(modem.phone) == 'string' && length(modem.phone)) info.phone = modem.phone;
		if (type(modem.firmware) == 'string' && length(modem.firmware)) info.firmware = modem.firmware;
		if (type(modem.imsi) == 'string' && length(modem.imsi)) info.imsi = modem.imsi;
		if (type(modem.iccid) == 'string' && length(modem.iccid)) info.iccid = modem.iccid;
		if (type(modem.sim_state) == 'string' && length(modem.sim_state)) info.sim_state = modem.sim_state;
		if (type(modem.home_operator) == 'string' && length(modem.home_operator)) info.home_operator = modem.home_operator;
		if (type(modem.operator_code) == 'string' && match(modem.operator_code, /^[0-9]{5,6}$/)) {
			info.operator_mcc = substr(modem.operator_code, 0, 3);
			info.operator_mnc = substr(modem.operator_code, 3);
		}
		if (type(modem.home_code) == 'string' && match(modem.home_code, /^[0-9]{5,6}$/)) {
			info.home_mcc = substr(modem.home_code, 0, 3);
			info.home_mnc = substr(modem.home_code, 3);
		}
		let q = input?.qmi;
		if (type(q) == 'object' && length(keys(q))) {
			info.radio_metrics = true;
			addRadioDetails(info, q);
			if (q.rsrp != null) info.rsrp = '' + q.rsrp;
			if (q.rsrq != null) info.rsrq = '' + q.rsrq;
			if (q.sinr != null) info.sinr = '' + q.sinr;
			if ((type(q.rssi) == 'int' || type(q.rssi) == 'double') && q.rssi < 0 && q.rssi >= -150) {
				info.rssi = '' + q.rssi;
				let r = int(q.rssi);
				info.csq = '' + (r >= -51 ? 31 : r <= -113 ? 0 : int((r + 113) / 2));
			} else if ((type(signal) == 'int' || type(signal) == 'double') && signal >= 0 && signal <= 100) {
				info.csq = '' + int((signal * 31 + 50) / 100);
			}
			if (type(q.csq) == 'int' && q.csq >= 0 && q.csq <= 31) info.csq = '' + q.csq;
			if (q.rscp != null) info.rscp = '' + q.rscp;
			if (q.ecio != null) info.ecio = '' + q.ecio;
			if (type(q.band) == 'string' && length(q.band)) {
				info.pband = q.band;
				if (baseMode != '-') info.mode = baseMode + ' | ' + q.band;
			}
			if (q.earfcn != null) info.earfcn = '' + q.earfcn;
			if (q.pci != null) info.pci = '' + q.pci;
			if (q.cid != null) {
				info.cid_dec = '' + q.cid;
				info.cid_hex = sprintf('%X', q.cid);
			}
			if (q.enbid != null) info.enbid = '' + q.enbid;
			if (type(q.lac) == 'int' && q.lac >= 0) {
				info.lac_dec = '' + q.lac;
				info.lac_hex = sprintf('%X', q.lac);
			}
			if (q.tac != null) {
				info.tac_dec = '' + q.tac;
				info.tac_hex = sprintf('%X', q.tac);
			}
			if (q.bs_distance != null && q.bs_distance > 0) info.bs_distance = '' + q.bs_distance;
			if (type(q.neighbors) == 'array' && length(q.neighbors)) {
				info.neighbors = map(filter(q.neighbors, c => type(c) == 'object'), (c) => ({
					rat: type(c.rat) == 'string' ? c.rat : '',
					band: type(c.band) == 'string' ? c.band : '',
					earfcn: c.earfcn != null ? '' + c.earfcn : '',
					pci: c.pci != null ? '' + c.pci : '',
					rsrp: c.rsrp != null ? '' + c.rsrp : '',
					rsrq: c.rsrq != null ? '' + c.rsrq : '',
					rssi: c.rssi != null ? '' + c.rssi : '',
					serving: c.serving ? 1 : 0,
				}));
			}
		}
		let b = input?.bearer;
		if (type(b) == 'object' && b.connected !== false && modem.connected !== false) {
			if (type(b.apn) == 'string' && length(b.apn)) info.iface_apn = b.apn;
			if (type(b.ip_type) == 'string' && length(b.ip_type)) info.iface_pdptype = b.ip_type;
			if (type(b.duration) == 'int' && b.duration >= 0) {
				let d = b.duration;
				info.conn_time_sec = '' + d;
				info.conn_time = sprintf('%dd, %02d:%02d:%02d', d / 86400, (d / 3600) % 24, (d / 60) % 60, d % 60);
			}
			if (type(b.rx_bytes) == 'int') info.rx = b.rx_bytes + ' B';
			if (type(b.tx_bytes) == 'int') info.tx = b.tx_bytes + ' B';
		}
		addTemperatures(info, input.temperatures);
		if (paired && type(input.measurements) == 'object') {
			for (let k, v in measurements(input.measurements)) info[k] = v;
		}
		output(info);
	}
} else if (action == 'sms' || action == 'count') {
	if (type(input) != 'array') exit(1);
	if (action == 'count') {
		print(length(input));
		exit(0);
	}
	let ids = {}, messages = [];
	for (let msg in input) {
		if (type(msg) != 'object' || type(msg.id) != 'string' || !length(msg.id)) continue;
		// 5gmodem's SMS deletion job uses numeric IDs. Hold the corresponding
		// opaque radio ID only in the current USB peer's temporary directory.
		let index = 0;
		for (let i = 0; i < length(msg.id); i++)
			index = (index * 131 + ord(msg.id, i)) % 1000000000;
		index = index + (arg == 'out' ? 1000000001 : 1);
		if (ids[index] && ids[index] != msg.id) die('Conflicting message IDs');
		if (ids[index]) continue;
		ids[index] = msg.id;
		let time = type(msg.time) == 'string' ? msg.time : '';
		let iso = match(time, /^([0-9]{4}-[0-9]{2}-[0-9]{2})T([0-9]{2}:[0-9]{2}:[0-9]{2})(\.[0-9]+)?(Z|([+-])([0-9]{2}):([0-9]{2}))$/);
		let offset = iso && iso[4] != 'Z' ? (int(iso[6]) * 60 + int(iso[7])) * (iso[5] == '-' ? -1 : 1) : 0;
		push(messages, { index, sender: type(msg.number) == 'string' ? msg.number : '',
			timestamp: iso ? iso[1] + ' ' + iso[2] : time, tz: iso ? sprintf('%+d', offset) : '',
			content: type(msg.text) == 'string' ? msg.text : '', reference: int(msg.reference) || 0,
			part: int(msg.part) || 1, total: int(msg.total) || 1 });
	}
	if (!writefile(path, sprintf('%J', ids))) exit(1);
	output({ msg: messages });
} else exit(1);
