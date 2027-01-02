'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { execFileSync } = require('node:child_process');

const root = path.resolve(__dirname, '../..');
const view = fs.readFileSync(path.join(root, 'htdocs/luci-static/resources/view/modem5g/5gdebug.js'), 'utf8');
const trigger = '[none] timer netdev\n';
const bank = (prefix, count, start = 1) => Array.from({length: count}, (_, i) => prefix + (i + start));
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'signal-leds-'));
const white = [1, 2, 3].map(n => 'white:signal' + n);
const green = [1, 2, 3].map(n => 'green:signal' + n);
const oem = green.map(name => 'oem:' + name);
const other = ['green:wan-online', 'green:lan', 'green:wlan-2ghz', 'green:wlan-5ghz', 'green:status'];

function install(name, script) {
    fs.writeFileSync(path.join(tmp, name), '#!/bin/sh\n' + script, { mode: 0o755 });
}

function board(names, id = 'test,unknown') {
    const dir = fs.mkdtempSync(path.join(tmp, 'leds-'));
    fs.writeFileSync(path.join(dir, 'board_name'), id + '\n');
    const read = (name, attr = 'brightness') => fs.readFileSync(path.join(dir, name, attr), 'utf8');
    names.forEach((name, i) => {
        fs.mkdirSync(path.join(dir, name));
        fs.writeFileSync(path.join(dir, name, 'max_brightness'), i % 2 ? '255' : '1');
        fs.writeFileSync(path.join(dir, name, 'brightness'), 'untouched');
        fs.writeFileSync(path.join(dir, name, 'trigger'), trigger);
    });
    function run(action, config = {}, snapshot = {}) {
        return execFileSync('busybox', ['ash', path.join(tmp, 'signal-leds.sh'), action], {
            encoding: 'utf8', timeout: 3000,
            env: { PATH: tmp + ':' + process.env.PATH, LEDS_DIR: dir,
                ...config, SNAPSHOT: JSON.stringify(snapshot) }
        }).trim();
    }
    function check(style, selected = [], config = {}) {
        assert.deepEqual(JSON.parse(run('detect', config)),
            style ? { available: 1, style, leds: selected.join(' ') } : { available: 0 });
    }
    function untouched(list = names) {
        for (const name of list) {
            assert.equal(read(name), 'untouched');
            assert.equal(read(name, 'trigger'), trigger);
        }
    }
    return { run, check, untouched, read, dir };
}

try {
    const script = fs.readFileSync(path.join(root, 'root/usr/share/5gmodem/signal-leds.sh'), 'utf8');
    fs.writeFileSync(path.join(tmp, 'signal-leds.sh'), script
        .replaceAll('/tmp/sysinfo/board_name', '"$LEDS_DIR/board_name"')
        .replaceAll('/tmp/5gmodem', tmp).replace('RES=/usr/share/5gmodem', 'RES="' + tmp + '"'));
    install('uci', [
        'case "$2:$3" in',
        '  get:*) printenv "${3##*.}" ;;',
        '  show:system) echo "$SYSTEM" ;;',
        '  show:5gmodem) echo "$BUTTONS" ;;',
        'esac'
    ].join('\n'));
    install('5gmodem.sh', [
        'if [ -n "$CLAIM" ]; then echo "none [timer]" > "$LEDS_DIR/$CLAIM/trigger"; fi',
        '[ "$SW_BG:$1:$2" = "1:cached:20" ] && echo "$SNAPSHOT"'
    ].join('\n'));
    install('jsonfilter', 'python3 -c \'import json,sys; print(json.load(sys.stdin).get(sys.argv[1], ""))\' "${2#@.}"\n');

    for (const bank of [white, green, oem]) {
        const b = board([...bank, ...other]);
        b.check('bars', bank);
        b.run('run', { signal_leds: '0' });
        b.untouched();
        for (const [snapshot, lit] of [
            [{ registration: 1, rsrp: -78 }, 3],
            [{ registration: 5, rsrp: -91 }, 2],
            [{ registration: 1, rsrp: -105 }, 1],
            [{ registration: '1', rsrp: '-', signal: '100' }, 3],
            [{ registration: 0, rsrp: -78 }, 0]
        ]) {
            b.run('once', {}, snapshot);
            bank.forEach((name, i) => assert.equal(b.read(name), i < lit ? b.read(name, 'max_brightness') : '0'));
        }
        b.run('once', { signal_leds_metric: 'sinr' }, { registration: 1, sinr: 5, rsrp: -78 });
        assert.deepEqual(bank.map(name => b.read(name)), ['1', '255', '0']);
        b.run('off');
        bank.forEach(name => assert.equal(b.read(name), '0'));
        b.untouched(other);
    }
    for (const names of [other, green.slice(0, 2), [white[0], green[1], green[2]], [...green, 'green:signal4']]) {
        const b = board(names);
        b.check(false);
        assert.equal(JSON.parse(b.run('once')).error, 'no leds');
        b.untouched();
    }
    const profiles = [
        ['cudy,lt400e-v1', bank('blue:signal', 3)],
        ['cudy,lt700-outdoor-v1', bank('green:mobile-', 3)],
        ['asus,4g-ax56', bank('white:rssi-', 3)],
        ['bolt,arion', bank('blue:sig', 3)],
        ['wavlink,ws-wn572hp3-4g', ['blue:rssilow', 'blue:rssimedium', 'blue:rssihigh']],
        ['teltonika,rutc50 teltonika,rutm50', bank('green:rssi-', 3)],
        ['tplink,archer-mr200', bank('white:signal', 4)],
        ['glinet,gl-x2000', bank('green:indicator-', 4)],
        ['glinet,gl-x3000 glinet,gl-xe3000', bank('green:5g:led', 4)],
        ['totolink,lr1200', bank('blue:rssi', 4)],
        ['meig,slt866', bank('blue:signal', 4)],
        ['mikrotik,chateau-5g-r17-ax', bank('green:mobile-', 5)],
        ['teltonika,rut230-v1', bank('green:signal-strength-', 5, 0)],
        ['teltonika,rut955 teltonika,rut955-h7v3c0', bank('green:signal', 5, 0)],
        ['teltonika,rut200 teltonika,rut241 teltonika,rut976 teltonika,rut9x1 teltonika,rut9x6 teltonika,rutm11',
            bank('green:rssi-', 5)],
        ['telco-electronics,x1', ['lowest', 'low', 'medium', 'high', 'highest'].map(s => 'green:modem-rssi-' + s)],
        ['tozed,zlt-s12-pro', bank('blue:signal', 5)],
        ['cudy,p2-v1', ['red:mobile', 'yellow:mobile', 'white:mobile'], 'level'],
        ['arcadyan,aw1000', ['red:signal', 'blue:signal', 'green:signal'], 'level'],
        ['teltonika,rutm30 zbtlink,zbt-z8114ax-ds', ['red:rssi', 'blue:rssi', 'green:rssi'], 'level'],
        ['dlink,dwr-960 dlink,dwr-961-a1', ['red:signal', 'green:signal'], 'level'],
        ['dlink,dwr-512-b dlink,dwr-921-c1 dlink,dwr-922-e2', ['red:sigstrength', 'green:sigstrength'], 'level']
    ];
    for (const [ids, names, style = 'bars'] of profiles) {
        for (const id of ids.split(' ')) {
            const b = board([...other, ...names].reverse(), id);
            b.check(style, names, { SYSTEM: "system.led_lan.sysfs='green:lan'" });
            b.untouched();
            board(names.slice(0, -1), id).check(false);
        }
        board(names).check(false);
    }
    // Wi-Fi RSSI, zero-based AP bars and dual modem activity must not match.
    board(bank('green:rssi', 5, 0), 'mikrotik,ltap-2hnd').check(false);
    board(bank('green:signal', 4, 0), 'yuncore,cpe830').check(false);
    board(bank('blue:mobile-', 2), 'mofinetwork,mofi5500-5gxelte').check(false);
    for (const [id, names, style] of [
        ['cudy,lt700-outdoor-v1', bank('green:mobile-', 3)],
        ['tplink,archer-mr200', bank('white:signal', 4)],
        ['teltonika,rut955', bank('green:signal', 5, 0)],
        ['cudy,p2-v1', ['red:mobile', 'yellow:mobile', 'white:mobile'], 'level'],
        ['dlink,dwr-960', ['red:signal', 'green:signal'], 'level']
    ]) {
        const b = board([...names, ...other], id);
        const cutoffs = {2: [-115, -100], 3: [-115, -100, -80], 4: [-115, -100, -90, -80],
            5: [-115, -110, -100, -90, -80]}[names.length];
        for (const [index, rsrp] of cutoffs.entries()) {
            b.run('once', {}, {registration: 1, rsrp});
            names.forEach((name, i) => {
                const on = style === 'level' ? i === index : i <= index;
                assert.equal(b.read(name), on ? b.read(name, 'max_brightness') : '0', id);
            });
        }
        b.run('off');
        names.forEach(name => assert.equal(b.read(name), '0'));
        b.untouched(other);
    }
    const p2 = board(['red:mobile', 'yellow:mobile', 'white:mobile'], 'cudy,p2-v1');
    for (const cfg of [{SYSTEM: "system.led_5g.sysfs='white:mobile'"},
        {BUTTONS: "5gmodem.@button[0].leds_on_short='green:lan=0 yellow:mobile=1'"}]) {
        assert.deepEqual(JSON.parse(p2.run('detect', cfg)), {available: 0, busy: 1});
        p2.run('off', cfg);
        p2.untouched();
    }
    fs.writeFileSync(path.join(p2.dir, 'white:mobile/trigger'), 'none timer [netdev]\n');
    assert.deepEqual(JSON.parse(p2.run('detect')), {available: 0, busy: 1});
    p2.run('once', {}, {registration: 1, rsrp: -115});
    p2.run('off');
    p2.untouched(['red:mobile', 'yellow:mobile']);
    assert.equal(p2.read('white:mobile'), 'untouched');
    assert.equal(p2.read('white:mobile', 'trigger'), 'none timer [netdev]\n');
    const five = bank('green:mobile-', 5);
    const chateau = board(five, 'mikrotik,chateau-5g-r17-ax');
    for (const [metric, value, count] of [['rsrq', -18, 2], ['sinr', 5, 4], ['signal', 45, 3], ['signal', 0, 0]]) {
        chateau.run('once', {signal_leds_metric: metric}, {registration: 1, [metric]: value});
        assert.equal(five.filter(name => chateau.read(name) !== '0').length, count);
    }
    // The trigger can be assigned while a metric snapshot is being prepared.
    const claimed = board(green);
    claimed.run('once', {CLAIM: green[1]}, {registration: 1, rsrp: -75});
    green.forEach(name => assert.equal(claimed.read(name), 'untouched'));
    assert.equal(claimed.read(green[1], 'trigger'), 'none [timer]\n');

    const both = board([...green, ...white]);
    both.check('bars', white);
    both.check('bars', green, { signal_leds_names: green.join(' ') });
    both.check(false, [], { signal_leds_names: oem.join(' ') });
    const rgb = ['red', 'green', 'blue'];
    const combo = board([...rgb, ...green]);
    combo.check('bars', green);
    combo.check('rgb', rgb, { signal_leds_style: 'rgb' });
    board(rgb).check('rgb', rgb);
    board(rgb).check(false, [], { signal_leds_style: 'bars' });
    const wan = rgb.map(name => name + ':wan');
    board(wan).check('rgb', wan);
    const online = {registration: 1, mode: 'LTE', ipaddr: '192.0.2.1'};
    const busy = {available: 0, busy: 1};
    for (const config of [{SYSTEM: "system.led_wan.sysfs='blue'"},
                          {BUTTONS: "5gmodem.@button[0].leds_on_short='green:lan=0 green=1'"}]) {
        config.signal_leds_style = 'rgb';
        assert.deepEqual(JSON.parse(combo.run('detect', config)), busy);
        combo.run('once', config, online);
        combo.run('off', config);
        combo.untouched();
    }
    for (const [channel, active] of [['blue:wan', 'none timer [netdev]\n'], ['red:wan', 'none [timer]\n']]) {
        const b = board(wan);
        fs.writeFileSync(path.join(b.dir, channel, 'trigger'), active);
        for (const attr of ['delay_on','delay_off']) fs.writeFileSync(path.join(b.dir, channel, attr), '500\n');
        assert.deepEqual(JSON.parse(b.run('detect')), busy);
        b.run('once', {}, online);
        b.run('off');
        assert.equal(b.read(channel,'trigger'), active);
        for (const led of wan) assert.equal(b.read(led), 'untouched');
    }
    const late = board(rgb);
    late.run('once', {CLAIM:'green'}, online);
    assert.equal(late.read('green','trigger'), 'none [timer]\n');
    for (const led of rgb) assert.equal(late.read(led), 'untouched');

    // Both stop_service and detect are separate processes from the blinking daemon.
    const blink = board(rgb);
    blink.run('once', {}, {registration:0});
    assert.equal(blink.read('red','trigger'), 'timer');
    fs.writeFileSync(path.join(blink.dir, 'red', 'trigger'), 'none [timer] netdev\n');
    blink.check('rgb', rgb);
    blink.run('once', {}, online);
    assert.equal(blink.read('blue'), '1');
    assert.equal(blink.read('red','trigger'), 'none');
    assert.equal(blink.read('green','trigger'), trigger);
    blink.run('once', {}, {registration:0});
    blink.run('off');
    assert.equal(blink.read('red','trigger'), 'none');
    blink.run('once', {}, {registration:0});
    fs.writeFileSync(path.join(blink.dir, 'red', 'delay_off'), '100\n');
    blink.run('off');
    assert.equal(blink.read('red','trigger'), 'timer');
    fs.writeFileSync(path.join(blink.dir, 'red', 'delay_off'), '500\n');
    assert.deepEqual(JSON.parse(blink.run('detect')), busy);
} finally {
    fs.rmSync(tmp, { recursive: true, force: true });
}

// The Modem page displays only the service's result, without holding up load().
async function testPage() {
    const L = {env: {}, resolveDefault: (p, fallback) => p.catch(() => fallback)};
    // Exercise the real load/render boundary after moving LED detection out of load().
    const load = new Function('L', 'uci', 'fs', 'return ({' +
        view.slice(view.indexOf('_load5g: function('), view.indexOf('renderProfiles: function(')) + '})._load5g()');
    const data = await load(L, {load: async () => {}, get: (c, s, k) => k === 'active_modem' ? '1-1' : '1234:0001'}, {
        list: async name => {
            assert.notEqual(name, '/sys/class/leds');
            return [];
        },
        exec_direct: async (name, args) => {
            assert.ok(name.endsWith('/modemswitch.sh'));
            return {wdmdrv: 'cdc_mbim', uiprofile: 'usb_dial=mbim\nusb_awake=1'}[args[0]];
        }
    });
    const parsed = new Function('res', view.match(/var uiProfile = [^;]+;/)[0] +
        view.match(/var wdmDriver = [^;]+;/)[0] + 'return [uiProfile, wdmDriver];')(data);
    assert.deepEqual(parsed, ['usb_dial=mbim\nusb_awake=1', 'cdc_mbim']);
    let reply, calls = 0;
    const rpc = {exec(file, args) {
        ++calls;
        assert.equal(file, '/usr/share/5gmodem/signal-leds.sh');
        assert.deepEqual(args, ['detect']);
        return Promise.resolve(reply);
    }};
    const E = (tag, attrs, children) => ({tag, attrs, children});
    class Widget {
        constructor(value, opts) { this.value = value; this.opts = opts; }
        render() { return {value: this.value, opts: this.opts, addEventListener() {}}; }
    }
    const page = new Function('L', 'fs', 'uci', 'ui', 'E', '_', 'return ({' +
        view.slice(view.indexOf('fillLeds: function('), view.indexOf('fillPortLabels: function(')) + '})')(
        L, rpc, {get: () => '0'}, {Dropdown: Widget, Checkbox: Widget}, E, t => t);
    async function rendered(info) {
        let block = null;
        const anchor = {parentNode: {insertBefore(node, before) {
            assert.equal(before, anchor);
            block = node;
        }}};
        reply = {code: 0, stdout: JSON.stringify(info)};
        await page.fillLeds(anchor);
        return JSON.stringify(block);
    }
    assert.equal(await rendered({available: 0}), 'null');
    assert.match(await rendered({available: 0, busy: 1}), /already in use/);
    assert.match(await rendered({available: 1, style: 'bars'}), /LED metric/);
    assert.match(await rendered({available: 1, style: 'level', leds: 'red:mobile yellow:mobile white:mobile'}), /red, yellow, white/);
    assert.match(await rendered({available: 1, style: 'rgb'}), /Modem status LED/);
    assert.equal(await rendered({available: 1, style: 'unknown'}), 'null');
    const before = calls;
    L.env.desktop = true;
    assert.equal(await rendered({available: 1, style: 'bars'}), 'null');
    assert.equal(calls, before);
}
testPage().catch(e => { console.error(e); process.exitCode = 1; });
