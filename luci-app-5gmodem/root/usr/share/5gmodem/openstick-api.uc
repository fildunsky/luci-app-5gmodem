'use strict';

import { stdin, writefile } from 'fs';

const modes = { auto: ['1', 'Auto'], '2g': ['8', '2G'], '3g': ['2', '3G'], '4g': ['4', '4G'] };
let action = ARGV[0], arg = ARGV[1], path = ARGV[2], iface = ARGV[3];
let netdev = ARGV[4], gateway = ARGV[5], ipaddr = ARGV[6];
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

if (action == 'snapshot' || action == 'bands') {
	let modem = input?.modem;
	if (type(modem) != 'object' || type(modem.present) != 'bool') exit(1);
	let available = type(modem.available) == 'array'
		? filter(modem.available, mode => modes[mode] != null) : [];
	if (action == 'bands') {
		output({ modem: 'AI OpenStick', currentmode: modes[modem.mode]?.[0] ?? '',
			modes: map(available, mode => ({ id: modes[mode][0], label: modes[mode][1] })),
			supported: [], enabled: [], nobandctl: 1 });
	} else {
		let technology = lc(modem.technology ?? '');
		let mode = { gsm: 'GSM', gprs: 'GPRS', edge: 'EDGE', umts: 'WCDMA',
			hspa: 'HSPA', lte: 'LTE', '2g': 'GSM', '3g': 'WCDMA', '4g': 'LTE' }[technology];
		let registered = modem.connected === true || modem.state == 'connected' ||
			modem.state == 'registered' || modem.registration == 'home' || modem.registration == 'roaming';
		let signal = modem.signal;
		let info = { backend: 'router', openstick: true, tether: 'router', tether_state: 'ready',
			modem: 'AI OpenStick', vidpid: '18d1:d001', protocol: 'rndis', iface_proto: 'dhcp', onbus: '1',
			path, iface, netdev, gateway, ipaddr,
			operator_name: type(modem.operator) == 'string' ? modem.operator : '',
			signal: (type(signal) == 'int' || type(signal) == 'double') && signal >= 0 && signal <= 100 ? '' + int(signal) : '-',
			mode: mode ?? modem.technology ?? '-', registration: modem.registration == 'roaming' ? '5' : registered ? '1' : '0',
			hl_modes: length(available) ? '1' : '0' };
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
