const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const dir = path.join(__dirname, '../../htdocs/luci-static/resources/view/modem5g');
const sms = fs.readFileSync(path.join(dir, 'sms.js'), 'utf8');
const util = fs.readFileSync(path.join(dir, 'mutil.js'), 'utf8');

function page(proto, selected, stored, standalone) {
	const entries = {
		'5gmodem.@5gmodem[0].active_modem': '1-1',
		'5gmodem.m_1_1.network': 'modem',
		'5gmodem.m_1_1.iface_proto': stored,
		'5gmodem.m_1_1.proto': proto,
		'5gmodem.sms.sms_via_mm': selected ? '1' : '0',
		'5gmodem.sms.readport': '/dev/ttyACM2',
		'network.modem.proto': proto
	};
	const ctx = vm.createContext({
		uci: { get: (...args) => entries[args.join('.')] },
		L: { env: { standalone } }, isFg360SmsModem: () => false, isOpenStickSmsModem: () => false
	});
	vm.runInContext(util.slice(util.indexOf('var MM_PROTOS'), util.indexOf('function pdpLabel')), ctx);
	ctx.mutil = { isOpenStick: () => false, isMMProto: ctx.isMMProto };
	vm.runInContext(sms.slice(sms.indexOf('function smsViaMM('), sms.indexOf('// Conversation key:')), ctx);
	return ctx;
}

test('stale MM preference does not hide AT storage controls', () => {
	for (const proto of ['fibocom', 'xmm', 'qmi', 'mbim', 'atc', 'ncm']) {
		const ctx = page(proto, true, 'modemmanager');
		assert.equal(ctx.smsViaMM(), false);
		assert.equal(ctx.sms_transport(), 'sms_tool · /dev/ttyACM2');
	}
	assert.equal(page(undefined, true, 'fibocom').smsViaMM(), false);
});

test('managed and direct SMS clients keep distinct names', () => {
	for (const proto of ['modemmanager','mbimp']) {
		assert.equal(page(proto, true).sms_transport(), 'ModemManager');
		assert.equal(page(proto, false).smsViaMM(), false);
	}
	for (const proto of ['mbim','qmi']) {
		assert.equal(page(proto, false, undefined, true).sms_transport(), proto.toUpperCase());
	}
});

test('portless sending requires the selected ModemManager transport', () => {
	assert.equal(page('modemmanager', true).smsCanSend(''), true);
	assert.equal(page('modemmanager', false).smsCanSend(''), false);
	assert.equal(page('qmi', true).smsCanSend(''), false);
	assert.equal(page('qmi', false).smsCanSend('/dev/ttyUSB0'), true);
});
