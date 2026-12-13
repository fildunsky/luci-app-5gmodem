'use strict';

import * as fs from 'fs';

// Read QMI TS over direct QMUX or through a QMI/MBIM proxy stream.
// Only the resulting temperature goes to stderr.
const basic_connect = 'a289cc33bcbb8b4fb6b0133ec2aae6df';
const proxy_control = '838cf7fb8d0d4d7f871ed71dbefbb39b';
const qmi = 'd1a30bc2f97a6e43bf65c7e24fb0f0d3';
const ts = 0x17, qmi_msg = 1;
const command_done = 0x80000003, indication = 0x80000007;
const sensors = ARGV[2] ? split(ARGV[2], ',') : ['pa', 'pa_1'];
let transaction = 0, qmi_transaction = 0, cid = 0, strongest = null;
let pending = {};
const direct = ARGV[1] == 'qmi';
const qmi_proxy = ARGV[1] == 'qmi-proxy';
let rx = fs.stdin, tx = fs.stdout;

function little(number, size) {
	let value = '';
	for (let i = 0; i < size; i++) value += chr((number >> (8 * i)) & 255);
	return value;
}

function read_le(value, offset, size) {
	let result = 0;
	for (let i = 0; i < size; i++) result |= ord(value, offset + i) << (8 * i);
	return result;
}

function uuid(hex_string) {
	let value = '';
	for (let i = 0; i < length(hex_string); i += 2)
		value += chr(hex(substr(hex_string, i, 2)));
	return value;
}

function write_frame(type, id, body) {
	let frame = little(type, 4) + little(12 + length(body), 4) + little(id, 4) + body;
	if (fs.stdout.write(frame) != length(frame) || !fs.stdout.flush())
		die('MBIM proxy write failed');
}

function read_exact(size) {
	let data = size ? rx.read(size) : '';
	if (length(data) != size) die('Short MBIM frame');
	return data;
}

function read_qmux() {
	let header = read_exact(3), size = read_le(header, 1, 2) + 1;
	if (ord(header) != 1 || size < 12 || size > 4096) die('Invalid QMUX header');
	return header + read_exact(size - 3);
}

function read_frame() {
	let header = read_exact(12);
	let size = read_le(header, 4, 4);
	if (size < 12 || size > 4096) die('Invalid MBIM frame size');
	return [read_le(header, 0, 4), read_le(header, 8, 4), read_exact(size - 12)];
}

function information(body, service, command, indicated) {
	let offset = indicated ? 32 : 36;
	if (length(body) < offset || read_le(body, 0, 4) != 1 || read_le(body, 4, 4) != 0 ||
	    substr(body, 8, 16) != uuid(service) || read_le(body, 24, 4) != command ||
	    length(body) != offset + read_le(body, offset - 4, 4))
		die('Invalid MBIM command result');
	return substr(body, offset);
}

function tlv(type, data) {
	return chr(type) + little(length(data), 2) + data;
}

function parse_tlvs(data) {
	let fields = {};
	while (length(data)) {
		if (length(data) < 3) die('Short QMI TLV');
		let size = read_le(data, 1, 2);
		if (size > length(data) - 3) die('Invalid QMI TLV size');
		fields[ord(data)] = substr(data, 3, size);
		data = substr(data, size + 3);
	}
	return fields;
}

function qmi_fields(frame, service, client, message, flags, seq) {
	let seq_size = service ? 2 : 1;
	let offset = 7 + seq_size;
	if (length(frame) < offset + 4 || ord(frame) != 1 || read_le(frame, 1, 2) != length(frame) - 1 ||
	    ord(frame, 4) != service || ord(frame, 5) != client || ord(frame, 6) != flags ||
	    (seq != null && read_le(frame, 7, seq_size) != seq) ||
	    read_le(frame, offset, 2) != message || read_le(frame, offset + 2, 2) != length(frame) - offset - 4)
		return null;
	return parse_tlvs(substr(frame, offset + 4));
}

function temperature(raw) {
	if (length(raw) != 4) return null;
	let bits = read_le(raw, 0, 4), exponent = (bits >> 23) & 255;
	if (exponent > 133) return null;
	if (exponent < 126) return 0;
	let value = ((bits & 0x7fffff) | 0x800000) / (1 << (150 - exponent));
	return (bits & 0x80000000) ? -value : value;
}

function accept_indication(frame) {
	if (!cid || !length(keys(pending)))
		return;
	let fields = qmi_fields(frame, ts, cid, 0x22, 4, null);
	if (length(fields?.[0x11]) != 4) return;
	let seq = read_le(fields[0x11], 0, 4), name = pending[seq];
	if (!name || fields[1] != chr(length(name)) + name) return;
	delete pending[seq];
	let value = temperature(fields[0x10]);
	if (value != null && value >= -40 && value <= 125 && (strongest == null || value > strongest))
		strongest = value;
}

function wait_reply(id, expected) {
	for (let count = 0; count < 40; count++) {
		let frame = read_frame();
		let type = frame[0], response_id = frame[1], body = frame[2];
		if (type == indication && length(body) >= 32 && substr(body, 8, 16) == uuid(qmi))
			accept_indication(information(body, qmi, qmi_msg, true));
		if (response_id != id || type == indication) continue;
		if (type != expected) die('MBIM command failed');
		return body;
	}
	die('Too many unrelated MBIM frames');
}

function mbim_set(service, command, data) {
	let id = ++transaction;
	write_frame(3, id, little(1, 4) + little(0, 4) + uuid(service) +
	            little(command, 4) + little(1, 4) + little(length(data), 4) + data);
	let body = wait_reply(id, command_done);
	let result = information(body, service, command, false);
	if (read_le(body, 28, 4) != 0) die('MBIM command failed');
	return result;
}

function query(service, client, message, data) {
	let seq = ++qmi_transaction;
	let sdu = chr(0) + little(seq, service ? 2 : 1) + little(message, 2) + little(length(data), 2) + data;
	let qmux = chr(1) + little(length(sdu) + 5, 2) + chr(0, service, client) + sdu;
	let fields;
	if (direct || qmi_proxy) {
		if (tx.write(qmux) != length(qmux) || !tx.flush()) die('QMUX write failed');
		for (let i = 0; i < 40 && !fields; i++) {
			let frame = read_qmux();
			accept_indication(frame);
			fields = qmi_fields(frame, service, client, message, service ? 2 : 1, seq);
		}
	} else {
		fields = qmi_fields(mbim_set(qmi, qmi_msg, qmux), service, client, message, service ? 2 : 1, seq);
	}
	if (length(fields?.[2]) != 4 || read_le(fields[2], 0, 2) != 0)
		die('QMI command failed');
	return fields;
}

function list_sensors(raw) {
	let count = length(raw) ? ord(raw) : 0;
	let offset = 1, found = [];
	if (count > 32) die('Invalid sensor count');
	for (let i = 0; i < count; i++) {
		let size = ord(raw, offset++);
		if (!size || size > 32 || offset + size > length(raw)) die('Invalid sensor string');
		push(found, substr(raw, offset, size));
		offset += size;
	}
	return filter(sensors, name => index(found, name) >= 0);
}

function open_proxy(port) {
	let path = '';
	for (let i = 0; i < length(port); i++) path += chr(ord(port, i), 0);
	let size = length(path);
	mbim_set(proxy_control, 1, little(12, 4) + little(size, 4) + little(2, 4) +
	         path + substr(chr(0, 0, 0), 0, (4 - size % 4) % 4));
	let id = ++transaction;
	write_frame(1, id, little(4096, 4));
	let opened = wait_reply(id, 0x80000001);
	if (length(opened) != 4 || read_le(opened, 0, 4)) die('MBIM proxy open failed');
	// Subscribe this client to QMI indications. The proxy merges client lists.
	mbim_set(basic_connect, 19, little(1, 4) + little(12, 4) + little(24, 4) +
	         uuid(qmi) + little(1, 4) + little(qmi_msg, 4));
}

try {
	let port = ARGV[0];
	if (!match(port ?? '', /^\/dev\/cdc-wdm[0-9]+$/)) exit(1);
	if (direct) {
		rx = fs.open(port, 'r');
		tx = fs.open(port, 'r+');
		if (!rx || !tx) exit(1);
	} else if (qmi_proxy) {
		// libqmi's internal CTL proxy-open request takes the device path.
		query(0, 0, 0xff00, tlv(1, port));
	} else {
		open_proxy(port);
	}
	let allocation = query(0, 0, 0x22, tlv(1, chr(ts)))[1];
	if (length(allocation) != 2 || ord(allocation) != ts || ord(allocation, 1) == 0 ||
	    ord(allocation, 1) == 255) exit(1);
	cid = ord(allocation, 1);
	let found = list_sensors(query(ts, cid, 0x20, '')[0x10]);
	for (let i = 0; i < length(found); i++) {
		let name = found[i], seq = i + 2;
		pending[seq] = name;
		query(ts, cid, 0x21, tlv(1, chr(length(name)) + name) +
		      tlv(2, chr(1)) + tlv(0x12, little(seq, 4)));
	}
	for (let i = 0; i < 40 && length(keys(pending)); i++) {
		if (direct || qmi_proxy) {
			accept_indication(read_qmux());
		} else {
			let frame = read_frame(), body = frame[2];
			if (frame[0] == indication && length(body) >= 32 && substr(body, 8, 16) == uuid(qmi))
				accept_indication(information(body, qmi, qmi_msg, true));
		}
	}
} catch (error) {}

if (cid) {
	try { query(0, 0, 0x23, tlv(1, chr(ts, cid))); }
	catch (error) {}
}
if (strongest == null) exit(1);
fs.stderr.write(sprintf('%.0f\n', strongest));
