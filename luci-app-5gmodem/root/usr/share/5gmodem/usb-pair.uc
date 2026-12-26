'use strict';
// Pairing v1. The first 24 hex digits pin the DER certificate. Only the
// remaining eight are a secret, sent once inside the authenticated tunnel.
import * as fs from 'fs';
const sha256 = require('digest').sha256;
const home = '/etc/5gmodem/usb-api/';
const run = '/var/run/5gmodem-api/';

export function nonce() {
	let f = fs.open('/dev/urandom', 'r');
	let bytes = f.read(32);
	f.close();
	if (length(bytes) != 32) die('Random source unavailable');
	return hexenc(bytes);
};

function store(path, value) {
	let buf = sprintf('%J\n', value);
	if (fs.writefile(path + '.new', buf) != length(buf) || !fs.rename(path + '.new', path))
		die('Cannot save pairing');
}

function uptime() { return int(split(fs.readfile('/proc/uptime'), '.')[0]); }

function operate(action, data) {
	let peers = json(fs.readfile(home + 'peers.json') || '{}');
	let pending = run + 'pending';
	if (action == 'certificate')
		return { cert: b64enc(fs.readfile(home + 'cert.der')) };
	if (action == 'list') {
		let list = map(keys(peers), id => ({ id, name: peers[id].name }));
		if (json(fs.readfile(home + 'peer.json')).digest) push(list, { id: 'legacy', name: 'API' });
		return list;
	}
	if (action == 'issue') {
		if (length(keys(peers)) >= 16) die('Revoke a controller first');
		let pin = substr(sha256(fs.readfile(home + 'cert.der')), 0, 24);
		let otp = substr(nonce(), 0, 8);
		store(pending, { digest: sha256(otp), until: uptime() + 120, left: 5 });
		return { code: pin + otp, expires: 120 };
	}
	if (action == 'cancel') {
		fs.unlink(pending);
		return { ok: true };
	}
	if (action == 'revoke') {
		if (data.id == 'legacy') {
			let config = json(fs.readfile(home + 'peer.json'));
			delete config.digest;
			store(home + 'peer.json', config);
			return { ok: true };
		}
		if (!exists(peers, data.id)) die('Unknown controller');
		delete peers[data.id];
		store(home + 'peers.json', peers);
		return { ok: true };
	}
	if (action == 'pair') {
		let p = json(fs.readfile(pending) || '{}');
		if (!p.digest || p.until <= uptime() || p.left <= 0 || length(keys(peers)) >= 16)
			return null;
		if (type(data.code) != 'string' || !match(data.code, /^[0-9a-f]{8}$/) || sha256(data.code) !== p.digest) {
			p.left--;
			store(pending, p);
			return null;
		}
		if (!fs.unlink(pending)) die('Cannot consume code');
		let password = substr(nonce(), 0, 32), id = substr(nonce(), 0, 16);
		peers[id] = { digest: sha256(password), name: index(['OpenWrt', 'Windows'], data.name) >= 0 ? data.name : 'Linux' };
		store(home + 'peers.json', peers);
		return { id, password };
	}
	if (action == 'check')
		return type(data.id) == 'string' && exists(peers, data.id) && peers[data.id].digest === data.digest;
	die('Unknown pairing operation');
}

export function pairing(action, data) {
	let lock = fs.open(run + 'lock', 'a');
	if (!lock || !lock.lock('x')) die('Cannot lock pairing');
	let result = operate(action, data);
	lock.close();
	return result;
};
