'use strict';
// Use the selected LuCI drivers. Never let a peer choose a device, port or program.
import * as fs from 'fs';
import * as mm from './usb-mm.uc';
const sha256 = require('digest').sha256;
const base = '/usr/share/5gmodem/';

function check(ok) { if (!ok) die('Unavailable'); }
function read(cmd) {
	let f = fs.popen(cmd + ' 2>/dev/null', 'r');
	check(f);
	let out = f.read('all');
	check(f.close() == 0);
	return trim(out);
}

function current(cacheOnly) {
	if (!fs.access(base + 'listmodems.sh')) return null;
	let devices = json(read(base + 'listmodems.sh'));
	check(type(devices) == 'array' && length(devices) == 1);
	let path = devices[0].path;
	check(type(path) == 'string' && match(path, /^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,80}$/));
	let row = json(read(base + '5gmodem.sh ' + (cacheOnly ? 'peek ' : 'cached 10 for=') + path));
	check(row.path == path && !row.error && !row.openstick && row.backend != 'router');
	if (row.iface_proto == 'modemmanager' || row.protocol == 'modemmanager')
		return { mm: true, path, row, model: row.modem || devices[0].model };
	check(row.age != null && int(row.age) >= 0 && int(row.age) <= 45);
	return { path, row, tty: devices[0].tty, owner: 'native:' + sha256(sprintf('%J',
		[path, devices[0].serial, row.vidpid, row.imei, row.iccid || row.imsi, row.iface_proto])) };
}

function status(row) {
	let mode = lc(row.mode || '');
	let connected = !!(row.ipaddr && row.ipaddr != '-' || row.ipaddr6 && row.ipaddr6 != '-');
	let modem = { present: true, model: row.modem, connected, operator: row.operator_name,
		registration: row.registration == '5' ? 'roaming' : row.registration == '1' ? 'home' : 'unknown',
		technology: match(mode, /5g|nr/) ? '5g' : match(mode, /4g|lte/) ? 'lte' :
			match(mode, /3g|umts|wcdma|hspa/) ? 'umts' : match(mode, /2g|edge|gsm|gprs/) ? 'gsm' : '',
		signal: int(row.signal), native_controls: !row.waiting_sim,
		native_sms: true, sms_read: !row.waiting_sim, sms_write: false, at_supported: false };
	let result = { modem };
	if (row.waiting_sim) modem.sim_state = row.sim_state || 'absent';
	else mm.radio(result, row);
	return result;
}

function controls(path, data) {
	let action = data.action, args = data.args;
	check(type(action) == 'string' && type(args) == 'array' && length(keys(data)) == 2);
	let cmd = base + 'bands.sh ';
	if (action == 'setall') {
		check(length(args) && length(args) <= 5);
		let seen = {};
		for (let arg in args) {
			check(type(arg) == 'string');
			let m = match(arg, /^(lte|nsa|sa|3g|2g)=(default|[1-9][0-9]{0,3}( [1-9][0-9]{0,3})*)$/);
			check(m && !seen[m[1]]);
			seen[m[1]] = true;
		}
	} else if (action == 'setmode') {
		check(length(args) == 1 && type(args[0]) == 'string' && match(args[0], /^[0-9]{1,6}$/));
		let view = json(read(cmd + 'mgmtjson for=' + path));
		check(length(filter(view.bands.modes, v => '' + v.id === args[0])));
	} else {
		check(!length(args) && index(['mgmtjson','json','jsonrefresh','applyresult','getmode'], action) >= 0);
	}
	let out = read(cmd + action + ' for=' + path + join('', map(args, a => " '" + a + "'")));
	if (action == 'setmode' || action == 'getmode') return { value: out };
	return { value: json(out) };
}

// A CMUX subchannel is safe to share only through the local poller's lock.
// Never use the raw serial fallback when another request holds the channel.
function cmux(s) {
	let port = s.row.cport;
	return s.path == 'ccci' && s.row.iface_proto == 'ccmni' && s.row.mm_running == '0' &&
		type(port) == 'string' && match(port, /^\/dev\/ttyMTK[0-9]+$/) &&
		type(s.tty) == 'array' && index(s.tty, port) >= 0 &&
		match(fs.readlink(port) || '', /^\/dev\/gsmtty[0-9]+$/);
}

// No port, program, path or AT text is accepted from a paired controller.
function trial(s, data) {
	let args = data.args;
	check(length(keys(data)) == 2 && type(args) == 'array' && length(args) &&
		!s.row.waiting_sim && fs.access(base + 'cell-trial.sh'));
	let cmd = base + 'bands.sh ';
	if (length(args) == 1 && args[0] === 'info') {
		if (fs.access('/tmp/5gmodem/trial-' + s.path + '/running')) return { value: 'active' };
		let view = json(read(cmd + 'mgmtjson for=' + s.path));
		let b = view.bands ?? view;
		if (b.cell_writeonly || !match(b.celllock || '', /^(off|cell [0-9]+ [0-9]+|arfcn [0-9]+)$/))
			return { value: 'unsupported' };
		return { value: (b.earfcn_only === 1 ? 'arfcn' : b.earfcn_only === 0 ? 'both' : 'cell') +
			(b.readonly ? '' : ' mask') };
	}
	for (let arg in args) check(type(arg) == 'string' && !match(arg, /[^a-z0-9:.-]/));
	if (!(length(args) == 1 && index(['status','stop'], args[0]) >= 0)) {
		check(length(args) >= 4 && length(args) <= 9 && index(['scan','soft','hard'], args[0]) >= 0 &&
			(args[0] === 'scan' || length(args) == 4) && index(['ping','speed'], args[1]) >= 0 &&
			index(['keep','band'], args[2]) >= 0);
		for (let item in slice(args, 3)) {
			let m = match(item, /^(0|[1-9][0-9]{0,4}):(-|0|[1-9][0-9]{0,2})$/);
			check(m && (m[2] == '-' || int(m[2]) <= 503));
		}
	}
	return { value: read(cmd + 'celltrial for=' + s.path + ' ' + join(' ', args)) };
}

// Only the explicitly paired LAN dashboard receives private display fields.
// Keep the public telemetry and the common radio schema free of identifiers.
function lanDisplay(result, row) {
	let fields = {};
	let board = replace(fs.readfile('/proc/device-tree/model') || '', /\x00/g, '');
	if (!board) {
		let f = fs.popen('ubus call system board', 'r');
		if (f) {
			let info = json(f.read('all'));
			if (f.close() == 0 && info) board = info.model;
		}
	}
	if (type(board) == 'string' && length(board) <= 128) fields.board = trim(board);
	if (!row.waiting_sim && row.sim_state != 'absent') {
		for (let k in ['imei', 'imsi', 'iccid'])
			if (type(row[k]) == 'string' && match(row[k], /^[0-9]{14,22}$/)) fields[k] = row[k];
	}
	if (result.modem.connected)
		for (let k in ['rx','tx']) {
			let raw = row[k + '_bytes'];
			if (type(raw) == 'string' && match(raw, /^[0-9]{1,20}$/))
				fields[k] = raw + ' B';
			else if (type(row[k]) == 'string' && match(row[k], /^[0-9]+([.,][0-9]+)? *[KMGTPE]?i?B$/))
				fields[k] = row[k];
		}
	if (row.backend == 'fg360') fields.thermal_family = 'fg360';
	result.lan_display = fields;
}

export function run(action, data, owner, allow_at, paired, lan) {
	let s = current(action == 'history');
	if (action == 'history') {
		check(paired && s && (s.mm ? mm.run('owner', null, null) : s.owner) === owner);
		let rows = json(read(base + '5gmodem.sh hist for=' + s.path));
		check(type(rows) == 'array');
		return { rows };
	}
	if (action == 'native-gps') {
		check(paired && s && (s.mm ? mm.run('owner', null, null) : s.owner) === owner);
		check(length(keys(data)) == 1 && type(data.action) == 'string' &&
			index(['caps', 'status', 'on', 'off'], data.action) >= 0);
		return json(read(base + 'gps.sh ' + data.action + ' for=' + s.path));
	}
	if (action == 'native-bands' && data.action === 'celltrial') {
		check(paired && s && (s.mm ? mm.run('owner', null, null) : s.owner) === owner);
		return trial(s, data);
	}
	if (s && (action == 'radio' || action == 'bands') && fs.access('/tmp/5gmodem/trial-' + s.path + '/running'))
		die('Cell trial in progress');
	if (!s || s.mm) {
		let result = mm.run(action, data, owner, allow_at === true);
		if (action == 'status' && s && lan && paired) lanDisplay(result, s.row);
		// Embedded modems can report "0" as the model. LuCI already resolves
		// the board name, even before the first full radio sample is ready.
		if (action == 'status' && s && type(s.model) == 'string' &&
		    !match(trim(s.model), /^(0|-+|unknown)?$/i))
			result.modem.model = trim(s.model);
		if (action == 'status' && paired && s && !s.row.waiting_sim && fs.access(base + 'cell-trial.sh'))
			result.modem.cell_trials = true;
		return result;
	}
	if (action == 'owner') return s.owner;
	check(s.owner === owner);
	let telstra = s.path == 'ccci' && s.row.iface_proto == 'telstra' &&
		fs.access('/usr/libexec/telstra/telstra-at');
	let at = allow_at !== false && !!(telstra || cmux(s));
	if (action == 'status') {
		let result = status(s.row);
		if (lan && paired) lanDisplay(result, s.row);
		result.modem.at_supported = at;
		if (paired && !s.row.waiting_sim && fs.access(base + 'cell-trial.sh')) result.modem.cell_trials = true;
		return result;
	}
	if (action == 'at') {
		check(at);
		let reply = read('AT_REQUIRE_LOCK=1 ' + base + 'atcmd.sh ' + (telstra ? 'ccci' : s.row.cport) +
			' ' + mm.atArgument(data) + ' 10');
		check(length(reply) > 0);
		return { reply };
	}
	check(!s.row.waiting_sim);
	if (action == 'native-bands') return controls(s.path, data);
	check(action == 'sms' || action == 'sms/outgoing');
	let box = action == 'sms' ? 'recv' : 'sent';
	let list = json(read('SMS_MODEM=' + s.path + ' ' + base + 'smsbridge.sh ' + box));
	check(type(list.msg) == 'array' && !list.error && current().owner === owner);
	let rows = [];
	for (let m in list.msg)
		push(rows, { id: '' + length(rows), number: m.sender, time: m.timestamp, text: m.content,
			reference: m.reference, part: m.part, total: m.total, tz: m.tz, storage: 'unknown' });
	return rows;
};
