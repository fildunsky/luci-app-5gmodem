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
		smsPath: () => '1-1', smsPort: key => entries['5gmodem.sms.' + key],
		uci: { get: (...args) => entries[args.join('.')] },
		L: { env: { standalone } }, isFg360SmsModem: () => false, isOpenStickSmsModem: () => false
	});
	vm.runInContext(util.slice(util.indexOf('var MM_PROTOS'), util.indexOf('function pdpLabel')), ctx);
	ctx.mutil = { isOpenStick: () => false, isMMProto: ctx.isMMProto };
	vm.runInContext(sms.slice(sms.indexOf('function smsViaMM('), sms.indexOf('function sms_is_number(')), ctx);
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

test('router badges never expose a synthetic LAN port, even during startup', () => {
	const ctx = page('router', false, undefined, true);
	ctx.smsPort = () => '/dev/5gmodem/web_lan_192_0_2_1';
	assert.equal(ctx.sms_transport(), '5gmodem LAN');
	ctx.smsPath = () => 'web_lan_192_0_2_1';
	ctx.smsPort = () => '';
	assert.equal(ctx.sms_transport(), '5gmodem LAN');
	ctx.smsPath = () => 'web_1_2';
	ctx.uci.get = (config, section, key) => key === 'backend' ? 'router' : '';
	assert.equal(ctx.sms_transport(), '5gmodem USB');
});

test('portless sending requires the selected ModemManager transport', () => {
	assert.equal(page('modemmanager', true).smsCanSend(''), true);
	assert.equal(page('modemmanager', false).smsCanSend(''), false);
	assert.equal(page('qmi', true).smsCanSend(''), false);
	assert.equal(page('qmi', false).smsCanSend('/dev/ttyUSB0'), true);
});

test('SMS page pins the selected tab even if another browser changes global UCI', async () => {
	const calls = [];
	const entries = {active_modem: 'ccci', readport: 'fg360', sendport: 'fg360'};
	const exec = (_, args) => {
		if (!args) return Promise.resolve('[{"path":"1-1","comm_port":"/dev/ttyUSB0"}]');
		calls.push(Array.from(args));
		return Promise.resolve('');
	};
	const ctx = vm.createContext({
		window: {sessionStorage: {getItem: () => '1-1'}},
		uci: {get: (_, sec, key) => entries[key]}, fs: {exec, exec_direct: exec}, _: s => s
	});
	vm.runInContext(sms.slice(sms.indexOf('var BRIDGE'), sms.indexOf('var PHONE_MQ')), ctx);
	await ctx.smsBindPage();
	assert.equal(ctx.smsPort('readport'), '/dev/ttyUSB0');
	assert.equal(ctx.smsPort('sendport'), '/dev/ttyUSB0');
	entries.active_modem = '2-2';
	for (const op of ['status', 'recv', 'seen', 'markread', 'delete-start', 'delete-status', 'send']) {
		await ctx.smsExec([op, '000', 'target'], op === 'send');
		assert.deepEqual(calls.pop(), ['target', '1-1', op, '000', 'target']);
	}
});
