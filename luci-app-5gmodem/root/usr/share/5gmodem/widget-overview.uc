'use strict';
// Passive view of already published snapshots. Never call listmodems, a
// collector, a protocol helper or a probe from the dashboard.
import * as fs from 'fs';
const dir = '/tmp/5gmodem/';
const health = dir + 'health/';
const now = int(split(fs.readfile('/proc/uptime') || '0', '.')[0]);

function read(path) {
	return trim(fs.readfile(path) || '');
}
function load(path) {
	try { return json(read(path)); } catch (e) { return null; }
}
function seconds(s) {
	return match(s || '', /^[0-9]{1,12}$/) ? int(s) : -1;
}
const tick = seconds(read(health + '.t'));
const live = tick >= 0 && tick <= now && now - tick <= 180;
const history = split(read(dir + 'stats/links'), '\n');
const seen = seconds(split(read(dir + 'stats/links.last'), ' ')[0]);
function watch(iface) {
	let w = { events: [] };
	if (!match(iface || '', /^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,62}$/)) return w;
	// Link history is bounded. Keep gaps, not just the successful observations.
	for (let line in history) {
		let cols = split(line, ' '), t = seconds(cols[0]), state = '';
		if (t < 0 || t > now) continue;
		for (let col in cols) {
			let f = split(col, ':');
			if (f[0] == iface && length(f) == 3) state = f[1];
		}
		push(w.events, [now - t, state]);
	}
	if (!live) return w;
	let state = split(read(health + iface), ' ')[0];
	if (!match(state, /^(up|down|gone|unknown)$/)) return w;
	w.health = state;
	if (state == 'up' && (split(read(health + '.access_' + iface), ' ')[0] == 'limited' ||
	    fs.stat(health + '.restricted_' + iface))) w.health = 'limited';
	if (seen >= 0 && seen >= tick - 180 && seen <= now && length(w.events) && w.events[-1][1] == 'manual') {
		w.health = 'manual';
		return w;
	}
	let note = split(read(health + '.recovery_' + iface), ' ');
	if (state != 'up' && match(note[0], /^(limited|traffic|silent|overflow|lost|wait|backup|exhausted|unknown)$/)) {
		w.reason = note[0];
		let due = seconds(note[1]);
		if (due > now && due - now < 86400) w.retry = due - now;
	}
	let step = split(read(health + iface + '.heal'), ' ');
	let ts = seconds(step[1]), last = seconds(read(dir + 'sw_last_' + iface));
	if (ts >= 0 && ts <= now && seconds(step[2]) > 0) {
		w.action = seconds(read(health + iface + '.radio')) >= ts ? 'radio' :
			[null, 'redial', 'restart', 'power'][int(step[0])];
		w.ago = now - ts;
	}
	let data = split(read(health + iface + '.nodata'), ' ');
	if (seconds(data[0]) > 0 && seconds(data[4]) > last && seconds(data[4]) <= now &&
	    match(w.reason || '', /^(silent|overflow|lost)$/)) last = int(data[4]);
	if (last >= 0 && last <= now && (!w.action || last > ts)) {
		w.action = 'redial';
		w.ago = now - last;
	}
	return w;
}

// Only the two latest device-counter records, never cell IDs or coordinates.
function samples(key, stamp) {
	let lines = split(read(dir + 'hist_' + key), '\n'), out = [];
	for (let i = length(lines) - 1; i >= 0 && length(out) < 2; i--) {
		let s = match(lines[i], /^([0-9]+) .*\|d [^ ]+ ([0-9.,KMGiTB-]+) ([0-9.,KMGiTB-]+) ([0-9-]+)$/);
		if (!s) continue;
		let t = seconds(s[1]);
		if (t > stamp + 1 || stamp - t > 90 || (!length(out) && stamp - t > 3)) break;
		if (length(out) && now - t - out[0][0] < 3) continue;
		unshift(out, [now - t, s[2], s[3], s[4]]);
	}
	return out;
}

// Match snap_key and usb_attachment_id in lib.sh, including the final '_'.
function generation(path, key) {
	let n = read('/sys/bus/usb/devices/' + path + '/devnum');
	let event = dir + 'usb_event_' + key;
	let e = fs.stat(event) ? read(event) : '0';
	return seconds(n) >= 0 && seconds(e) >= 0 ? n + '-' + e : null;
}
// No receiver operation here. Only the selected, visible map needs coordinates.
function position(path, key, gen) {
	let name = 'm_' + substr(key, 0, length(key) - 1) + (gen ? '_' + gen : '');
	let j = load(dir + 'gnss_last_' + name + '.json');
	if (type(j) != 'object' || j.state != 'on' || type(j.ts) != 'int') return null;
	let age = time() - j.ts;
	if (age < 0 || age >= 600) return null;
	let g = { age, sats: j.sats, fix: j.fix || 0 };
	if (ARGV[1] == 'map' && g.fix && j.lat != null && j.lon != null) {
		g.lat = j.lat;
		g.lon = j.lon;
	}
	return g;
}

function snapshot(path) {
	let key = replace(path, /[^a-zA-Z0-9]/g, '_') + '_';
	let cache = dir + 'metrics_' + key;
	let usb = match(path, /^[0-9]+-[0-9.]+$/);
	let gen = usb ? generation(path, key) : null;
	if (usb && !gen) return null;
	let stamp = seconds(read(cache + '.stamp'));
	let j = load(cache + '.json');
	if (type(j) != 'object' || j.path !== path || j.error || j.onbus == '0' ||
	    stamp < 0 || stamp > now || now - stamp >= 90 || seconds(read(cache + '.stamp')) != stamp ||
	    (usb && (j.usb_generation !== gen || read(cache + '.json.owner') != gen || generation(path, key) != gen)))
		return null;

	let out = { age: now - stamp, watch: watch(j.iface), samples: samples(key, stamp) };
	if (j.dial_pending === true && out.age < 15) out.watch.dialing = true;
	for (let k in ['path','modem','operator_name','mode','rsrp','sinr','registration','sim_state',
		'usb_generation','iface','data_connected','rsrq','pband'])
		if (j[k] != null) out[k] = j[k];
	if (ARGV[2] == 'second' && ARGV[0] !== path) {
		for (let k in ['signal','bandwidth','s1band','s2band','s3band','s4band','s1state','s2state','s3state',
			's4state','mtemp','bs_distance','conn_time_sec','rx','tx','rx_bytes','tx_bytes','simslot','backend',
			'protocol','iface_proto','home_operator','operator_mcc','operator_mnc','roaming','mimo','rank'])
			if (j[k] != null) out[k] = j[k];
	}
	if (out.data_connected == null) {
		let v4 = split(j.ipaddr || '', '/')[0], v6 = lc(split(j.ipaddr6 || '', '/')[0]);
		out.data_connected = !!((match(v4, /^[0-9]+(\.[0-9]+){3}$/) && !match(v4, /^(0\.|127\.|169\.254\.)/)) ||
			(index(v6, ':') >= 0 && !match(v6, /^(::$|::1$|fe[89ab][0-9a-f]:|ff[0-9a-f]{2}:)/)));
	}
	if (path === ARGV[0] && (ARGV[1] == 'status' || ARGV[1] == 'map'))
		out.gps = position(path, key, gen);
	if (usb && generation(path, key) != gen) return null;
	return out;
}

let rows = [], list = load(dir + 'listmodems.cache');
if (type(list) == 'array') for (let m in list) {
	if (type(m) != 'object') continue;
	let path = m.path;
	if (type(path) != 'string' || !match(path, /^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,95}$/)) continue;
	let row = snapshot(path);
	if (!row && match(path, /^[0-9]+-[0-9.]+$/) && !fs.stat('/sys/bus/usb/devices/' + path)) continue;
	push(rows, row || { path, modem: m.model });
}
print(sprintf('%J', { modems: rows }));
