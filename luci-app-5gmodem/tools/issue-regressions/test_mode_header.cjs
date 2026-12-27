'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const views = path.resolve(__dirname, '../../htdocs/luci-static/resources/view/modem5g');
const { formatModeDisplay: mode } = new Function('baseclass', 'networkcard', 'icons', 'workbench',
    fs.readFileSync(path.join(views, 'mutil.js'), 'utf8'))({ extend: obj => obj }, {}, {}, {});

assert.equal(mode('4G', { pband: 'B3' }), '4G | B3 (1800 MHz)');
assert.equal(mode('LTE', { pband: 'B3 @20 MHz', s1band: 'B7', s1state: 'deactivated' }),
    '4G | B3 (1800 MHz)');
assert.equal(mode('4G', { pband: 'B3', s1band: 'B3' }), '4G+ | B3 (1800 MHz) + B3 (1800 MHz)');
assert.equal(mode('5G | 4G', { pband: 'B1', s1band: 'n78' }), '5G | 4G | B1 (2100 MHz) + n78 (3500 MHz)');
assert.equal(mode('4G | B7 (2600 MHz)', { pband: 'B3' }), '4G | B7 (2600 MHz)');
assert.equal(mode('LTE_CA', { pband: '-' }), '4G+');
assert.equal(mode('3G', { pband: 'B7' }), '3G');
assert.equal(mode('4G'), '4G');

const pair = { pband: 'B3 (1800 MHz)', s1band: 'B1', s1earfcn: '525' };
assert.equal(mode('5G NSA | 4G B3 (1800 MHz)', pair), '5G | 4G B3 (1800 MHz) + B1 (2100 MHz)');
assert.equal(mode('4G+ B3 + B1', pair), '4G+ | B3 (1800 MHz) + B1 (2100 MHz)');
assert.equal(mode('LTE B3', { ...pair, s1state: 'inactive' }), '4G | B3 (1800 MHz)');
assert.equal(mode('LTE B3', { ...pair, s1band: 'B3' }), '4G+ | B3 (1800 MHz) + B3 (1800 MHz)');
assert.equal(mode('LTE-A B3 + B7', pair), '4G+ | B3 (1800 MHz) + B7 (2600 MHz)');
assert.equal(mode('5G NSA B3 + n78', { ...pair, s2band: 'n78' }),
    '5G | B3 (1800 MHz) + n78 (3500 MHz) + B1 (2100 MHz)');
