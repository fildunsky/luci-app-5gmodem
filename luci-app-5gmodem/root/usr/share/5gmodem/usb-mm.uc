'use strict';
// ModemManager alone owns the radio. Never open AT or QMI ports here.
import { measurements } from './usb-fields.uc';
import * as fs from 'fs';
const sha256 = require('digest').sha256;

function check(ok) { if (!ok) die('Unavailable'); }
function mm(args, raw) {
	let f = fs.popen('/usr/bin/mmcli --timeout=12 ' + args + (raw ? '' : ' -J') + ' 2>/dev/null', 'r');
	check(f);
	let s = f.read('all');
	check(f.close() == 0);
	return raw ? s : json(s);
}
function number(path, kind) {
	let part = '/org/freedesktop/ModemManager1/' + kind + '/';
	check(type(path) == 'string' && index(path, part) == 0);
	let id = substr(path, length(part));
	check(match(id, /^[0-9]{1,10}$/));
	return id;
}

function read() {
	let paths = mm('-L')['modem-list'];
	check(type(paths) == 'array' && length(paths) == 1);
	let args = '-m ' + number(paths[0], 'Modem');
	let m = mm(args).modem, g = m.generic;
	check(m['dbus-path'] == paths[0] && g.sim && g.sim != '--');
	let owner = sha256(sprintf('%J', [paths[0], g['device-identifier'], g.sim]));
	return { args, owner, g, network: m['3gpp'] };
}

function bands(values) {
	check(type(values) == 'array' && length(values) && length(values) <= 256);
	let out = [];
	for (let b in values) {
		check(type(b) == 'string' && match(b, /^[a-z][a-z0-9-]{0,30}$/) &&
			b != 'unknown' && b != 'any' && index(out, b) < 0);
		push(out, b);
	}
	return sort(out);
}

export function selection(g, data) {
	let available = bands(g['supported-bands']), wanted = bands(g['current-bands']);
	check(length(keys(data)));
	for (let old in wanted) check(index(available, old) >= 0);
	for (let key, value in data) {
		check(key == 'lte' || key == '3g');
		let prefix = key == 'lte' ? 'eutran-' : 'utran-';
		let possible = filter(available, b => index(b, prefix) == 0);
		check(length(possible) && type(value) == 'string');
		let chosen = possible;
		if (value != 'default') {
			check(match(value, /^[1-9][0-9]{0,2}( [1-9][0-9]{0,2})*$/));
			chosen = map(split(value, ' '), n => prefix + n);
		}
		wanted = filter(wanted, b => index(b, prefix) != 0);
		for (let b in chosen) {
			check(index(possible, b) >= 0 && index(wanted, b) < 0);
			push(wanted, b);
		}
	}
	return sort(wanted);
};

function mode(text) {
	let m = match(text || '', /^allowed: (([2345]g|any)(, [2345]g)*); preferred: (none|[2345]g)$/);
	if (!m) return null;
	let rats = split(m[1], ', ');
	let key = length(rats) > 1 || m[1] == 'any' ? 'auto' : m[1];
	return { key, allowed: join('|', rats), preferred: m[4], score: m[1] == 'any' ? 100 : length(rats)*2 + (m[4]=='none' ? 1 : 0) };
}
function modes(g) {
	let choices = {};
	for (let text in g['supported-modes'] || []) {
		let choice = mode(text);
		if (choice && choice.key != '5g' && (!choices[choice.key] || choices[choice.key].score < choice.score))
			choices[choice.key] = choice;
	}
	return choices;
}

// Use the same serialized poll as LuCI. Never send the raw snapshot (SIM
// identifiers, phone number, APN, etc.) to a controller. A missing sample
// must not block login, SMS or band controls.
function sample(g) {
	let device = match(g.physdev || g.device || '', /\/([A-Za-z0-9._:-]+)$/);
	if (!device || !match(device[1], /^([0-9]+-[0-9.]+|[0-9a-fA-F]+\.remoteproc|[0-9a-fA-F:.]+)$/)) return;
	let path = device[1];
	let file = '/tmp/5gmodem/metrics_' + replace(path, /[^A-Za-z0-9]/g, '_') + '_';
	let stamp = trim(fs.readfile(file + '.stamp', 32) || '');
	let age = match(stamp, /^[0-9]+$/) ? int(fs.readfile('/proc/uptime')) - int(stamp) : -1;
	if (age < 0 || age >= 10) {
		// The existing poll lock and TTL coalesce simultaneous Web/LuCI reads.
		// The path above is a single validated kernel device name.
		system("SW_BG=1 /usr/share/5gmodem/5gmodem.sh cached 10 for=" + path +
			" </dev/null >/dev/null 2>&1 &");
	}
	if (age < 0 || age > 30) return;
	let row = json(fs.readfile(file + '.json', 65536));
	if (row.path != path || row.error || row.waiting_sim ||
	    (row.imei && row.imei != '-' && g['equipment-identifier'] && g['equipment-identifier'] != '--' &&
	     row.imei != g['equipment-identifier'])) return;
	return row;
}

export function radio(result, row) {
	function num(v) {
		let m = match('' + v, /^(-?[0-9]{1,12}(\.[0-9]+)?)( MHz| dBm| &deg;C)?$/);
		return m ? +m[1] : null;
	}
	let q = {};
	for (let k in ['csq','rssi','rsrp','rsrq','sinr','rscp','ecio','earfcn','pci','enbid',
	               'bs_distance','txpower','bandwidth','maxdl','maxul','cqi','ri']) {
		let n = num(row[k]);
		if (n != null) q[k] = n;
	}
	for (let k in ['cid','tac','lac']) {
		let n = num(row[k + '_dec']);
		if (n != null) q[k] = n;
	}
	if (match(row.pband || '', /^[Bn][0-9]{1,4}( \([0-9.]+ MHz\))?$/)) q.band = row.pband;
	if (index(['off','2rx','4rx','noant'], row.rxdiv) >= 0) q.rxdiv = row.rxdiv;
	let chains = [], ports = split(row.antports || '', /\s+/);
	let offset = length(filter(ports, p => match(p, /^0:/))) ? 1 : 0;
	for (let port in slice(ports, 0, 4)) {
		let a = split(port, ':');
		if (!match(a[0], /^[0-4]$/) || num(a[1]) == null) continue;
		let entry = { port: int(a[0]) + offset, rsrp: num(a[1]) };
		if (num(a[2]) != null) entry.rsrq = num(a[2]);
		if (num(a[3]) != null) entry.rssi = num(a[3]);
		push(chains, entry);
	}
	if (length(chains)) q.rx_chains = chains;
	if (type(row.neighbors) == 'array') {
		q.neighbors = [];
		for (let c in slice(row.neighbors, 0, 64)) {
			if (type(c) != 'object' || num(c.pci) == null) continue;
			let cell = { serving: c.serving == 1 };
			if (type(c.rat) == 'string') cell.rat = c.rat;
			for (let k in ['pci','earfcn','rsrp','rsrq','rssi']) {
				let n = num(c[k]);
				if (n != null) cell[k] = n;
			}
			if (match('' + c.band, /^[Bn]?[0-9]{1,4}$/)) cell.band = '' + c.band;
			push(q.neighbors, cell);
		}
	}
	result.qmi = q;
	result.measurements = measurements(row);
	let names = { modem: 'Modem', pmic: 'PMIC', pa: 'PA', cpu: 'CPU', gpu: 'GPU',
		cpu0_1: 'CPU cores 0-1', cpu2_3: 'CPU cores 2-3', board: 'Board', bat: 'Battery',
		charger: 'Charger', camera: 'Camera' };
	let temps = { modem: num(row.mtemp) };
	for (let t in split(row.temps || '', /\s+/)) {
		let parts = split(t, '=');
		if (names[parts[0]] && num(parts[1]) != null) temps[parts[0]] = num(parts[1]);
	}
	result.temperatures = [];
	for (let key, value in temps)
		if (value != null && value >= -50 && value <= 150)
			push(result.temperatures, { name: names[key], celsius: value });
	if (result.modem.connected) {
		let duration = num(row.conn_time_sec);
		if (duration != null && duration >= 0) result.bearer = { connected: true, duration };
	}
};

function status(s) {
	let g = s.g, info = s.network, current = mode(g['current-modes']);
	let modem = { present: true, model: g.model, state: g.state, connected: g.state == 'connected',
		technology: (g['access-technologies'] || [])[0], operator: info['operator-name'],
		operator_code: info['operator-code'], registration: info['registration-state'],
		signal: int(g['signal-quality'].value), available: keys(modes(g)), mode: current ? current.key : '',
		sms_read: true, sms_write: false, at_supported: false, partial_bands: true };
	try {
		let selected = bands(g['current-bands']);
		let available = bands(g['supported-bands']);
		for (let b in selected) check(index(available, b) >= 0);
		modem.current_bands = selected;
		modem.supported_bands = available;
	} catch (e) {}
	let result = { modem };
	try {
		let row = sample(g);
		if (row) radio(result, row);
	} catch (e) {}
	return result;
}
function messages(s, outgoing) {
	let paths = mm(s.args + ' --messaging-list-sms')['modem.messaging.sms'];
	check(type(paths) == 'array' && length(paths) <= 256);
	let rows = [];
	for (let path in paths) {
		let id = number(path, 'SMS');
		let msg = mm('-s ' + id).sms, props = msg.properties;
		check(msg['dbus-path'] == path);
		if (props.state != (outgoing ? 'sent' : 'received')) continue;
		push(rows, { id, number: msg.content.number, text: msg.content.text, time: props.timestamp,
			storage: props.storage == 'sm' ? 'sim' : (props.storage == 'me' ? 'modem' : 'unknown') });
	}
	check(read().owner == s.owner);
	return rows;
}

// netifd may reconnect on a ModemManager disconnect event after a write
// has already succeeded. Only follow the single link that was up before it.
function connectedLink(s) {
	if (s.g.state != 'connected') return null;
	let bus = require('ubus').connect();
	let links = filter(bus.call('network.interface', 'dump').interface, r =>
		r.proto == 'modemmanager' && r.up && !r.pending && r.autostart &&
		index(s.g.ports, r.l3_device + ' (net)') >= 0);
	if (length(links) != 1) return null;
	return { bus, object: 'network.interface.' + links[0].interface, device: links[0].l3_device };
}

function failed(link) {
	return link && link.proto == 'modemmanager' && link.available && !link.up && !link.pending &&
		length(filter(link.errors || [], e => e.code == 'MM_CONNECT_FAILED')) > 0;
}

function settle(link, owner) {
	if (!link) return;
	let retried = false, stable = 0;
	for (let i = 0; i < 32; i++) {
		sleep(500);
		let status = link.bus.call(link.object, 'status');
		check(status && status.proto == 'modemmanager');
		if (status.up && !status.pending && status.l3_device == link.device) {
			if (++stable >= 4) return;
			continue;
		}
		stable = 0;
		if (!retried && failed(status)) {
			sleep(1000);
			let s = read();
			check(owner == s.owner && index(s.g.ports, link.device + ' (net)') >= 0);
			if (s.g.state == 'disabled' && failed(link.bus.call(link.object, 'status'))) {
				retried = true;
				link.bus.call(link.object, 'up');
			}
		}
	}
	die('Link not restored');
}

// Pass exactly one printable AT line as a single shell argument, including
// quoted APNs and apostrophes. The driver validates its own command syntax.
export function atArgument(data) {
	let cmd = data.command;
	check(length(keys(data)) == 1 && type(cmd) == 'string' && length(cmd) <= 512 &&
	      match(cmd, /^[Aa][Tt]/));
	for (let i = 2; i < length(cmd); i++) {
		let byte = ord(substr(cmd, i, 1));
		check(byte >= 32 && byte <= 126);
	}
	return "'" + join("'\\''", split(cmd, "'")) + "'";
};

export function run(action, data, owner, allow_at) {
	let s = read();
	if (action == 'owner') return s.owner;
	check(owner == s.owner);
	// Opt in only on a verified MM command channel. Never try raw AT
	// against an integrated remoteproc modem even if it advertises ports.
	let at = allow_at && index(s.g.device || '', 'remoteproc') < 0 &&
		index(s.g.physdev || '', 'remoteproc') < 0 && s.g.plugin != 'qcom-soc' &&
		length(filter(s.g.ports || [], p => match(p, /\(at\)$/))) > 0;
	if (action == 'status') {
		let result = status(s);
		result.modem.at_supported = !!at;
		return result;
	}
	if (action == 'at') {
		check(at);
		return { reply: trim(mm(s.args + ' --command=' + atArgument(data), true)) };
	}
	if (action == 'sms' || action == 'sms/outgoing') return messages(s, action == 'sms/outgoing');
	if (action == 'bands') {
		let want = join('|', selection(s.g, data));
		if (want != join('|', bands(s.g['current-bands']))) {
			let link = connectedLink(s);
			mm(s.args + " --set-current-bands='" + want + "'", true);
			settle(link, owner);
			let after = read();
			check(after.owner == owner && join('|', bands(after.g['current-bands'])) == want);
		}
	} else if (action == 'radio') {
		check(length(keys(data)) == 1 && index(['auto','2g','3g','4g'], data.mode) >= 0);
		let choice = modes(s.g)[data.mode];
		check(choice);
		let link = connectedLink(s);
		mm(s.args + " --set-allowed-modes='" + choice.allowed + "' --set-preferred-mode=" + choice.preferred, true);
		settle(link, owner);
		let after = read();
		check(after.owner == owner && mode(after.g['current-modes']).key == data.mode);
	} else die('Unsupported operation');
	return { ok: true };
};
