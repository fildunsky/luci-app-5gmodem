const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '../../htdocs/luci-static/resources/view/modem5g');
const source = name => fs.readFileSync(path.join(root, name + '.js'), 'utf8');
const view = {extend: o => o};
const workbench = new Function('baseclass', source('workbench'))(view);
const input = {value: 'AT+CFUN?'};
const win = {_sendatLmPort: '/dev/5gmodem/example'};
let buttons, calls = [];
const ui = {showModal: (_, nodes) => { buttons = nodes[2].children; }, hideModal() {}};
const page = new Function('view','workbench','document','window','L','ui','E','_', source('sendat'))(
    view, workbench, {getElementById: () => input}, win, {env: {atConsole: true}}, ui,
    (tag, attrs, children) => ({tag, attrs, children}), t => t);
page._hist = [];
page.handleCommand = (_, args) => calls.push(args[1]);
page.handleGo();
assert.deepEqual(calls, ['AT+CFUN?']);
for (const cmd of ['AT+CFUN=0','AT+QFASTBOOT','AT+EPOF']) {
    input.value = cmd;
    buttons = null;
    page.handleGo();
    assert.ok(buttons);
    buttons[0].attrs.click();
    assert.equal(calls.length, 1);
}
input.value = 'AT+CFUN=1,1';
buttons[2].attrs.click();
assert.equal(calls.length, 1);
page.handleGo();
buttons[2].attrs.click();
assert.deepEqual(calls, ['AT+CFUN?', 'AT+CFUN=1,1']);

async function unavailableTest() {
    const win = {};
    const selected = '000.remoteproc';
    let row = {path: selected, mm_running: '1'};
    const modem = {path: selected, tty: ['/dev/wwan0at1']};
    const rpc = {
        read_direct: async () => '', list: async () => [],
        exec_direct: async (cmd, args) => {
            if (cmd.endsWith('/listmodems.sh')) return JSON.stringify([modem]);
            assert.equal(cmd, '/usr/share/5gmodem/5gmodem.sh');
            assert.deepEqual(args, ['cached','5','for=' + selected]);
            return JSON.stringify(row);
        }
    };
    const env = {};
    const uci = {load: async () => {}, get: (c, s, option) =>
        ({active_modem: selected, atport: '/dev/ttyUSB9'})[option]};
    const create = (tag, attrs, children) => ({tag, attrs, children});
    const page = new Function('view','document','window','L','E','_','fs','uci','modemtabs',
        source('sendat'))(view, {getElementById: () => true}, win,
        {env, resolveDefault: p => p}, create, t => t, rpc, uci, {attach() {}});
    await page._load5g();
    assert.equal(win._sendatUnavailable, true);
    assert.equal(page.render().children, 'AT unavailable');
    row = {path: 'other', mm_running: '0'};
    await page._load5g();
    assert.equal(win._sendatUnavailable, true);
    env.atConsole = true;
    modem.at_console = 'api-unavailable';
    await page._load5g();
    assert.equal(win._sendatUnavailable, true);
    assert.equal(page.render().children, 'AT unavailable');
    modem.at_console = 'api';
    await page._load5g();
    assert.equal(win._sendatUnavailable, false);
}
unavailableTest().catch(e => { console.error(e); process.exitCode = 1; });

// Both dashboards share the AT view. Selecting a saved template only fills
// the input. The ordinary confirmation remains mandatory at send time.
async function favoriteTest() {
    const data = new Map(), sent = [];
    let modal, pending;
    const store = {
        getItem: key => data.get(key),
        setItem: (key, value) => data.set(key, value), removeItem: key => data.delete(key)
    };
    const element = (tag, attrs, children) => ({
        tag, attrs, children, value: attrs.value || '', focus() {},
        appendChild(node) { this.children.push(node); },
        set innerHTML(_) { this.children = []; }
    });
    const field = element('input', {value: 'AT+CFUN=0'});
    const panel = element('div', {}, []);
    const browser = {_sendatLmVp: 'test', _sendatLmModel: 'one', _sendatLmPort: 'test'};
    const modalUI = {showModal: (_, nodes) => { modal = nodes; }, hideModal() {}};
    let file = '{}', failure = false;
    const target = '/etc/5gmodem/modem/at-favorites.json';
    const rpc = {
        read_direct: path => path === target ? Promise.resolve(file) : new Promise(resolve => { pending = resolve; }),
        exec: async (command, args, env) => {
            assert.equal(command, '/usr/share/5gmodem/setopt.sh');
            assert.deepEqual(args, ['favorites']);
            if (failure) return {code:1};
            const {key, action, items, previous} = JSON.parse(env.TG_AT_FAVORITES);
            const groups = JSON.parse(file);
            let rows = groups[key] || [];
            if (action === 'import') rows.push(...items);
            else {
                const item = items[0];
                assert.equal(previous, rows.find(r => r.code === item.code)?.name ?? null);
                rows = rows.filter(r => r.code !== item.code);
                if (action === 'put') rows.unshift(item);
                else assert.equal(action, 'remove');
            }
            if (rows.length) groups[key] = rows;
            else delete groups[key];
            file = JSON.stringify(groups);
            return {code:0, stdout:JSON.stringify({rows})};
        }
    };
    const errors = [];
    modalUI.addNotification = (_, message) => errors.push(message.children);
    const screen = new Function('view','workbench','document','window','L','ui','E','_','localStorage','fs',
        source('sendat'))(view, workbench, {getElementById: () => field}, browser, {env: {atConsole: true}},
        modalUI, element, t => t, store, rpc);
    screen._hist = [];
    screen._t = {input: field, list: panel, file: {value: 'generic.user'}};
    screen.handleCommand = (_, args) => sent.push(args[1]);
    const old = screen.handleFileChange('generic.user');
    await screen.editFavorite();
    modal[1].value = 'Radio';
    await modal[3].children.at(-1).attrs.click();
    pending('ATI');
    await old;
    assert.equal(screen._t.file.value, '__favorites__');
    assert.equal(panel.children[0].children[0].children[0], 'Radio');
    field.value = '';
    panel.children[0].attrs.click();
    assert.equal(field.value, 'AT+CFUN=0');
    assert.deepEqual(sent, []);
    screen.handleGo();
    assert.equal(modal[1].tag, 'pre');
    assert.deepEqual(sent, []);
    browser._sendatLmModel = 'two';
    assert.deepEqual((await screen.readFavorites())[screen.favoriteKey()] || [], []);
    browser._sendatLmModel = 'one';
    await screen.editFavorite();
    modal[1].value = 'Renamed';
    await modal[3].children.at(-1).attrs.click();
    assert.equal(data.has(screen.favoriteKey()), false);
    data.clear();
    await screen.handleFileChange('__favorites__');
    assert.equal(panel.children[0].children[0].children[0], 'Renamed');
    await screen.editFavorite();
    await modal[3].children[0].attrs.click();
    assert.deepEqual((await screen.readFavorites())[screen.favoriteKey()] || [], []);
    assert.deepEqual(sent, []);
    const key = screen.favoriteKey();
    data.set(key, JSON.stringify([{name: 'Imported', code: 'ATI', type: 'cmd'}]));
    const button = {remove() {}};
    screen.importFavorites(button);
    failure = true;
    await modal[2].children.at(-1).attrs.click();
    assert.ok(data.has(key));
    assert.deepEqual(errors, ['Could not save favorites.']);
    failure = false;
    await modal[2].children.at(-1).attrs.click();
    assert.equal(data.has(key), false);
    assert.equal(JSON.parse(file)[key][0].code, 'ATI');
    const another = new Function('view','window','ui','fs',source('sendat'))(
        view, {...browser, _sendatLmModel:'two'}, modalUI, rpc);
    another._t = {file:{}};
    another.fillList = another.saveSettingsToLocalStorage = () => {};
    const item = {type:'cmd',name:'Signal',code:'AT+CSQ'};
    assert.deepEqual(await Promise.all([screen,another].map(v =>
        v.saveFavorites(v.favoriteKey(),'put',[item],null))),[true,true]);
    assert.deepEqual(JSON.parse(file)[key].map(r=>r.code),['AT+CSQ','ATI']);
    assert.deepEqual(JSON.parse(file)[another.favoriteKey()],[item]);
    file = 'broken';
    await screen.editFavorite();
    assert.equal(errors.at(-1), 'Could not load favorites.');
    assert.equal(file, 'broken');
    assert.deepEqual(sent, []);
}
favoriteTest().catch(error => { console.error(error); process.exitCode = 1; });
