'use strict';

import { stdin, writefile } from 'fs';

const modes = { auto: ['1', 'Auto'], '2g': ['8', '2G'], '3g': ['2', '3G'], '4g': ['4', '4G'] };
let action = ARGV[0], arg = ARGV[1], path = ARGV[2], iface = ARGV[3];
let netdev = ARGV[4], gateway = ARGV[5], ipaddr = ARGV[6], ipaddr6 = ARGV[7];
let input = json(stdin);
function output(value) { printf('%J\n', value); }

function addTemperatures(info, sensors) {
	if (type(sensors) != 'array') return;
	// AI OpenStick labels the two CPU clusters separately. The card has one CPU reading.
	let values = {};
	for (let s in sensors) {
		if (type(s) != 'object' || type(s.name) != 'string') continue;
		let t = s.celsius;
		if ((type(t) != 'int' && type(t) != 'double') || t < -50 || t > 150) continue;
		let key;
		if (s.name == 'Модем' || s.name == 'Modem') key = 'modem';
		else if (s.name == 'Графика' || s.name == 'GPU') key = 'gpu';
		else if (match(s.name, /^(Ядра|CPU cores) (0(-|–)1|2(-|–)3)$/)) key = 'cpu';
		else continue;
		if (values[key] == null || t > values[key]) values[key] = t;
	}
	if (values.modem == null) return;
	info.mtemp = values.modem + ' &deg;C';
	info.temps = join(' ', map(keys(values), key => key + '=' + values[key]));
}

function bandNums(arr, prefix) {
	let out = [];
	if (type(arr) != 'array') return out;
	let re = prefix == 'eutran-' ? /^eutran-([0-9]+)$/ : /^utran-([0-9]+)$/;
	for (let b in arr) {
		let m = match(lc(b ?? ''), re);
		if (m) push(out, int(m[1]));
	}
	return sort(out, (a, b) => a - b);
}

if (action == 'snapshot' || action == 'bands') {
	let modem = input?.modem;
	if (type(modem) != 'object' || type(modem.present) != 'bool') exit(1);
	let available = type(modem.available) == 'array'
		? filter(modem.available, mode => modes[mode] != null) : [];
	if (action == 'bands') {
		let supLte = bandNums(modem.supported_bands, 'eutran-');
		let enLte = bandNums(modem.current_bands, 'eutran-');
		let sup3g = bandNums(modem.supported_bands, 'utran-');
		let en3g = bandNums(modem.current_bands, 'utran-');
		let out = {
			modem: 'AI OpenStick',
			currentmode: modes[modem.mode]?.[0] ?? '',
			modes: map(available, mode => ({ id: modes[mode][0], label: modes[mode][1] })),
			supported: map(supLte, b => ({ band: b })),
			enabled: enLte,
			supported3g: map(sup3g, b => ({ band: b })),
			enabled3g: en3g
		};
		if (!length(supLte) && !length(sup3g)) out.nobandctl = 1;
		output(out);
	} else {
		let technology = lc(modem.technology ?? '');
		let mode = { gsm: 'GSM', gprs: 'GPRS', edge: 'EDGE', umts: 'WCDMA',
			hspa: 'HSPA', lte: 'LTE', '2g': 'GSM', '3g': 'WCDMA', '4g': 'LTE' }[technology];
		let registered = modem.connected === true || modem.state == 'connected' ||
			modem.state == 'registered' || modem.registration == 'home' || modem.registration == 'roaming';
		let signal = modem.signal;
		let baseMode = mode ?? modem.technology ?? '-';
		let info = { backend: 'router', openstick: true, tether: 'router', tether_state: 'ready',
			modem: 'AI OpenStick', vidpid: '18d1:d001', protocol: 'rndis', iface_proto: 'dhcp', onbus: '1',
			path, iface, netdev, gateway, ipaddr,
			ipaddr6: (type(ipaddr6) == 'string' && length(ipaddr6)) ? ipaddr6 : '-',
			operator_name: type(modem.operator) == 'string' ? modem.operator : '',
			signal: (type(signal) == 'int' || type(signal) == 'double') && signal >= 0 && signal <= 100 ? '' + int(signal) : '-',
			mode: baseMode, registration: modem.registration == 'roaming' ? '5' : registered ? '1' : '0',
			hl_modes: length(available) ? '1' : '0' };
		if (type(modem.imei) == 'string' && length(modem.imei)) info.imei = modem.imei;
		if (type(modem.phone) == 'string' && length(modem.phone)) info.phone = modem.phone;
		if (type(modem.firmware) == 'string' && length(modem.firmware)) info.firmware = modem.firmware;
		if (type(modem.imsi) == 'string' && length(modem.imsi)) info.imsi = modem.imsi;
		if (type(modem.iccid) == 'string' && length(modem.iccid)) info.iccid = modem.iccid;
		if (type(modem.sim_state) == 'string' && length(modem.sim_state)) info.sim_state = modem.sim_state;
		if (type(modem.home_operator) == 'string' && length(modem.home_operator)) info.home_operator = modem.home_operator;
		if (type(modem.operator_code) == 'string' && length(modem.operator_code) >= 5) {
			info.operator_mcc = substr(modem.operator_code, 0, 3);
			info.operator_mnc = substr(modem.operator_code, 3);
		}
		if (type(modem.home_code) == 'string' && length(modem.home_code) >= 5) {
			info.home_mcc = substr(modem.home_code, 0, 3);
			info.home_mnc = substr(modem.home_code, 3);
		}
		let q = input?.qmi;
		if (type(q) == 'object' && length(keys(q))) {
			info.radio_metrics = true;
			if (q.rsrp != null) info.rsrp = '' + q.rsrp;
			if (q.rsrq != null) info.rsrq = '' + q.rsrq;
			if (q.sinr != null) info.sinr = '' + q.sinr;
			if (q.rssi != null) {
				info.rssi = '' + q.rssi;
				let r = int(q.rssi);
				info.csq = '' + (r >= -51 ? 31 : r <= -113 ? 0 : int((r + 113) / 2));
			} else if ((type(signal) == 'int' || type(signal) == 'double') && signal >= 0 && signal <= 100) {
				info.csq = '' + int((signal * 31 + 50) / 100);
			}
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
			if (q.tac != null) {
				info.tac_dec = '' + q.tac;
				info.tac_hex = sprintf('%X', q.tac);
			}
			if (q.bs_distance != null && q.bs_distance > 0) info.bs_distance = '' + q.bs_distance;
			if (type(q.neighbors) == 'array' && length(q.neighbors)) {
				info.neighbors = map(q.neighbors, (c) => ({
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
		if (type(b) == 'object') {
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
			content: type(msg.text) == 'string' ? msg.text : '', reference: 0, part: 1, total: 1 });
	}
	if (!writefile(path, sprintf('%J', ids))) exit(1);
	output({ msg: messages });
} else exit(1);
