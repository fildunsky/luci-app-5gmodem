'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const root = path.resolve(__dirname, '../../htdocs/luci-static/resources/view/modem5g');
const source = name => fs.readFileSync(path.join(root, name + '.js'), 'utf8');
const base = { extend: value => value };
const card = new Function('baseclass', source('networkcard'))(base);
const mutil = new Function('baseclass', 'networkcard', 'icons', 'workbench', source('mutil'))(base, card, {}, {});

function fn(file, name, deps = {}) {
    const code = source(file);
    const start = code.indexOf('function ' + name + '(');
    assert.ok(start >= 0);
    return new Function('mutil', ...Object.keys(deps), 'return ' + code.slice(start, code.indexOf('\n}', start) + 2))(
        mutil, ...Object.values(deps));
}
const sender = fn('sms', 'sms_fmt_sender');
function dialogKey(prefix, enabled = '1') {
    const uci = { get: (_, section, k) => ({ prefix: enabled, pnumber: prefix })[k] };
    return fn('sms', 'sms_dlg_key', {
        sms_is_number: fn('sms', 'sms_is_number'), sms_destination: fn('sms', 'sms_destination', { uci })
    });
}
const key = dialogKey('+7');
const label = fn('5gstats', 'prettyTrafficLabel');
const popup = fn('5gdetail', 'SIMdata', { ui: { itemlist: (_, rows) => rows }, E: () => ({}), _: s => s });

test('international MSISDNs keep their country code across the shared views', () => {
    // Synthetic numbers include 10 and 11 digits, where the old SMS and card masks collided.
    for (const prefix of ['84', '81', '82', '852', '853', '855', '856', '86', '880', '886',
        '1', '33', '44', '49', '61', '62', '66', '90', '91', '971', '998']) {
        for (const length of [10, 11, 12, 15]) {
            const phone = '+' + prefix.padEnd(length, '0');
            const sim = { phone, home_mcc: '250' };
            assert.equal(mutil.formatPhone(phone, sim), phone);
            assert.equal(popup(JSON.stringify(sim)).at(-1), phone);
            assert.equal(sender(phone), phone);
            assert.equal(label('SIM · ' + phone), 'SIM · ' + phone);
        }
    }
});

test('use the home SIM only for a domestic trunk prefix, including in roaming', () => {
    const local = '80000000000', formatted = '+7 (000) 000-00-00';
    for (const raw of ['+70000000000', '70000000000', '+7 000 000-00-00', formatted]) {
        assert.equal(mutil.formatPhone(raw), formatted);
        assert.equal(sender(raw), formatted);
        assert.equal(label('SIM · ' + raw), 'SIM · ' + formatted);
    }
    // The fallback only reads the MCC. Keep the subscriber portion masked.
    for (const sim of [{home_mcc:'250'}, {home_mcc:401}, {imsi:'250************'}]) {
        assert.equal(popup({...sim, phone:local, operator_mcc:'452'}).at(-1), formatted);
    }
    for (const sim of [undefined, {}, {operator_mcc:'250'}, {home_mcc:'452', operator_mcc:'250'}]) {
        assert.equal(mutil.formatPhone(local, sim), local);
        assert.equal(mutil.formatPhone('84000000000', sim), '84000000000');
    }
    assert.equal(sender(local), local);
    assert.equal(sender('0000000000'), '0000000000');
});

test('display leaves short codes, masks, sender names and international separators intact', () => {
    for (const raw of ['000100', '*000#', '000', '80000000000#', '+700000#####', 'ID70000000000',
        '+84 00 000 0000', '+852-0000-0000', '0084000000000', '+7 000', '+7 000 000 0000 ext']) {
        assert.equal(mutil.formatPhone(raw, {home_mcc:'250'}), raw);
        assert.equal(sender(raw), raw);
    }
    assert.equal(label('sim-80000000000'), 'ICCID: 80000000000');
    assert.equal(label('ICCID: 70000000000'), 'ICCID: 70000000000');
});

test('SMS contacts and threads distinguish identical suffixes and keep local aliases', () => {
    const tail = '4000000000';
    const keys = ['+7', '+8', '+1', '+44', '+84', '+86'].map(p => key(p + tail));
    assert.equal(new Set(keys).size, keys.length);
    for (const prefix of ['', '7', '8', '007']) assert.equal(key(prefix + tail), keys[0]);
    assert.equal(key('+84 00 000 0000'), key('0084000000000'));
    assert.equal(key('+44' + tail), key('44' + tail));
    assert.notEqual(key('+' + tail), key(tail));
    assert.notEqual(key('000100'), key('0100'));
    assert.equal(key('Service'), key('SERVICE'));
});

test('only national ten-digit senders follow the configured SMS prefix', () => {
    const tail = '4000000000';
    for (const prefix of ['1','33','44','49','84','91','971','998']) {
        const local = dialogKey('+' + prefix);
        assert.equal(local(tail), local('+' + prefix + tail));
        assert.equal(local('400 000-00-00'), local('00' + prefix + tail));
        assert.notEqual(local(tail), local('+7' + tail));
        assert.notEqual(local(tail), local('8' + tail));
        for (const raw of ['+7' + tail, '8' + tail, '+8400000000', '000100', '000', 'Service']) {
            assert.equal(local(raw), key(raw));
        }
        assert.notEqual(dialogKey('+' + prefix, '0')(tail), local('+' + prefix + tail));
    }
});
