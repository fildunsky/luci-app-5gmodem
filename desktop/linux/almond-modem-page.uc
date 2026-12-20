'use strict';

import * as fs from 'fs';

const dir = '/run/5gmodem-lcd/';
const cells = {
	status: [0, 0, 2, 1], operator: [2, 0, 2, 1],
	apn: [0, 3, 1, 1], sms: [1, 3, 1, 1], priorities: [2, 3, 1, 1], toggle: [3, 3, 1, 1]
};
const states = {
	disabled: 'Готов к подключению', enabling: 'Подготовка радио',
	searching: 'Поиск сети', registered: 'Зарегистрирован',
	connecting: 'Дозвон', connected: 'Подключён', disconnecting: 'Отключение',
	failed: 'Ошибка модема', locked: 'SIM заблокирована'
};

export function state() {
	try { return json(fs.readfile(dir + 'state.json')) ?? {}; }
	catch (error) { return {}; }
}

export function connection_seconds(data) {
	let link = data.link ?? {};
	if (link.started_ms == null || link.sampled_ms == null) return link.seconds;
	let clock_now = clock(true);
	let now_ms = clock_now[0] * 1000 + int(clock_now[1] / 1000000);
	if (now_ms < link.sampled_ms || now_ms - link.sampled_ms > 30000) return null;
	return max(0, int((now_ms - link.started_ms) / 1000));
}

function duration(seconds) {
	if (seconds == null) return '—';
	return sprintf('%02d:%02d:%02d', int(seconds / 3600), int(seconds / 60) % 60, seconds % 60);
}

function widget_duration(seconds) {
	if (type(seconds) != 'int' || seconds < 0) return null;
	return sprintf('%dd, %s', int(seconds / 86400), duration(seconds % 86400));
}

export function widgets(data) {
	if (!data.modem?.name) return null;
	let tele = {};
	try { tele = json(fs.readfile('/tmp/5gmodem/tele.json')) ?? {}; }
	catch (error) {}
	return {
		model: tele.model ?? data.modem.name, operator: tele.oper ?? data.modem.operator,
		signal: tele.sig, mode: tele.mode ?? data.modem.mode, rsrp: tele.rsrp, rsrq: tele.rsrq,
		sinr: tele.sinr, rssi: data.metrics?.rssi, temp: tele.temp, csq: data.metrics?.csq,
		band: tele.band, ca: tele.ca, ip: data.link?.ipv4 ?? data.link?.ipv6,
		apn: data.apn, conn_time: widget_duration(connection_seconds(data))
	};
}

function cell(area, item, columns, rows, gap) {
	columns ??= 4;
	rows ??= 4;
	gap ??= 5;
	let [column, row, width, height] = item;
	let x = area.x + int((area.w + gap) * column / columns);
	let y = area.y + int((area.h + gap) * row / rows);
	return {
		x, y,
		w: area.x + int((area.w + gap) * (column + width) / columns) - gap - x,
		h: area.y + int((area.h + gap) * (row + height) / rows) - gap - y
	};
}

function reading(value, unit) {
	return value == null ? '—' : sprintf('%d%s', int(value), unit ?? '');
}

function connection_tiles(data, tile, place, temp) {
	let modem = data.modem ?? {};
	tile(place(0, 2),
	     {label: 'Время соединения', value: duration(connection_seconds(data)), reading: true, tone: 1}, 'duration');
	tile(place(2, 1),
	     {label: reading(modem.signal, '%'), value: '—', number: modem.signal, reading: true, tone: 1}, 'signal');
	if (temp != null)
		tile(place(3, 1),
		     {label: 'Температура', value: reading(temp, '°C'), reading: true, tone: 1}, 'temp');
}

export function draw(area, data, tile, radio_card) {
	let modem = data.modem ?? {}, link = data.link ?? {};
	let tele = widgets(data) ?? {};
	let mode = trim((modem.mode ?? '') + ' ' + (tele.ca || tele.band || ''));
	let state_text = data.error || (data.busy ? 'Дозвон…' :
		modem.sim_state == 'absent' ? 'Ожидание SIM' : states[modem.state] ?? 'Ожидание модема');
	let uplinks = data.uplinks ?? [];
	let primary = filter(uplinks, u => index(u.primary, '4') >= 0)[0] ??
	              filter(uplinks, u => index(u.primary, '6') >= 0)[0];
	let name = modem.name || 'Нет USB-модема';
	tile(cell(area, cells.status), {label: name, value: state_text, tone: modem.state == 'connected' ? 2 : 1}, 'status');
	let brand = modem.roaming && modem.home_operator ? modem.home_operator : modem.operator;
	tile(cell(area, cells.operator), {label: brand ?? '—', value: mode, sim: modem.sim_operator_code ?? modem.operator_code ?? '', tone: 1}, 'operator');
	if (link.ipv4 || !link.ipv6)
		tile(cell(area, [0, 1, link.ipv6 ? 2 : 4, 1]),
		     {label: 'IPv4', value: link.ipv4 ?? '—', reading: true, tone: 1}, 'ip');
	if (link.ipv6)
		tile(cell(area, link.ipv4 ? [2, 1, 2, 1] : [0, 1, 4, 1]),
		     {label: 'IPv6', value: link.ipv6, wrap: !!link.ipv4, tone: 1}, 'ipv6');
	if (radio_card)
		radio_card(cell(area, [0, 2, 4, 1]), data.metrics ?? {});
	else
		connection_tiles(data, tile, (col, width) => cell(area, [col, 2, width, 1]), tele.temp);
	if (modem.connection_owner == 'web') {
		tile(cell(area, [0, 3, 2, 1]), {label: 'SMS и настройки', value: '5gmodem Web', tone: 1}, 'web');
		tile(cell(area, [2, 3, 2, 1]), {label: 'Приоритеты', value: primary?.name ?? '—', tone: 1}, 'priorities');
		return;
	}
	let models = {
		apn: {label: 'APN', value: data.apn || 'Авто', tone: 1},
		sms: {label: 'SMS', value: 'Входящие', tone: 1},
		priorities: {label: 'Приоритеты', value: primary?.name ?? '—', tone: 1},
		toggle: {label: data.enabled === false ? 'Подключить' : 'Отключить', tone: data.enabled === false ? 2 : 3}
	};
	for (let item in models) tile(cell(area, cells[item]), models[item], item);
}

export function action(area, x, y) {
	if (state().modem?.connection_owner == 'web') {
		let hit = cell(area, [2, 3, 2, 1]);
		return x >= hit.x && x < hit.x + hit.w && y >= hit.y && y < hit.y + hit.h ? 'priorities' : null;
	}
	for (let item in ['apn', 'sms', 'priorities', 'toggle']) {
		let hit = cell(area, cells[item]);
		if (x >= hit.x && x < hit.x + hit.w && y >= hit.y && y < hit.y + hit.h) return item;
	}
	return null;
}

function uplink_tiles(area, data, offset) {
	let uplinks = data.uplinks ?? [], items = [];
	let tile_height = length(uplinks) <= 2 ? 2 : 1;
	offset = max(0, min(offset, int(max(0, length(uplinks) - 1) / 6) * 6));
	for (let i = 0; i < 6 && i + offset < length(uplinks); i++) {
		let u = uplinks[offset + i], ipv4 = u.metrics['4'], ipv6 = u.metrics['6'];
		let main = length(u.primary) != 0;
		let main6 = index(u.primary, '6') >= 0 && index(u.primary, '4') < 0;
		let label = main6 ? 'Основное IPv6' :
		            main ? 'Основное' : 'Метрика';
		push(items, {
			box: cell(area, [(i % 2) * 2, int(i / 2) * tile_height, 2, tile_height]),
			command: u.editable ? u.device : null,
			model: { label: u.name, value: u.address || '—', wrap: index(u.address, ':') >= 0,
			         note: label + ' · ' + (main6 ? ipv6 : ipv4 ?? ipv6), reading: true, tone: main ? 2 : 1,
			         sim: u.kind == 'mobile' ? u.sim ?? '' : null,
			         symbol: u.kind == 'mobile' ? null :
			                 u.kind == 'wifi' ? 'wifi_st' : u.kind == 'ethernet' ? 'eth' :
			                 u.kind == 'wireguard' || u.kind == 'tun' || u.kind == 'vpn' ? 'vpn' : 'network' }
		});
	}
	if (!length(uplinks))
		push(items, {box: cell(area, [0,0,4,1]), model: {label:'Нет активных подключений'}});
	if (data.priority_error)
		push(items, {box: cell(area, length(uplinks) > 6 ? [1,3,2,1] : [0,3,4,1]),
		             model: {label:'Приоритет не изменился', value:data.priority_error, tone:3}});
	if (length(uplinks) > 6) {
		if (offset > 0) push(items, {box: cell(area, [0,3,1,1]), command:-6, model:{label:'← Назад'}});
		if (offset + 6 < length(uplinks))
			push(items, {box: cell(area, [3,3,1,1]), command:6, model:{label:'Дальше →'}});
	}
	return items;
}

export function priorities(area, data, tile, offset) {
	for (let item in uplink_tiles(area, data, offset)) tile(item.box, item.model);
}

export function priority_hit(area, data, x, y, offset) {
	for (let item in uplink_tiles(area, data, offset)) {
		let b = item.box;
		if (x >= b.x && x < b.x + b.w && y >= b.y && y < b.y + b.h) return item.command;
	}
	return null;
}

export function request(action, value) {
	let file = dir + 'request.json';
	if (fs.writefile(file + '.new', sprintf('%J', {action, value})))
		fs.rename(file + '.new', file);
}

export function sms_snapshot() {
	try { return json(fs.readfile(dir + 'sms.json')); }
	catch (error) { return null; }
}

let sms_seq = 0;
export function sms_request(action, message) {
	if (action != 'refresh' && (!message?.id || !message?.key)) return null;
	let pid = int(split(fs.readfile('/proc/self/stat') ?? '', ' ', 2)[0]);
	let token = sprintf('%d-%d-%08d', time(), pid, ++sms_seq);
	let path = dir + 'sms-requests/' + token + '.json';
	if (fs.writefile(path + '.new', sprintf('%J', {action, id:message?.id, key:message?.key})) &&
	    fs.rename(path + '.new', path)) return token;
	return null;
}

function radio_metrics(area, data, tile, overview_has_radio_card) {
	let metrics = data.metrics ?? {};
	let radio_cell = (col, row, width) => cell(area, [col, row, width, 1], 4, 3, 6);
	if (overview_has_radio_card) {
		let serving = data.serving_cell ?? {};
		tile(radio_cell(0, 0, 1),
		     {label: 'MCC MNC', value: data.modem?.operator_code || '—', reading: true, tone: 1});
		tile(radio_cell(1, 0, 1),
		     {label: 'CSQ', value: reading(metrics.csq, '/31'), reading: true, tone: 1});
		tile(radio_cell(2, 0, 1), {label: 'PCI', value: reading(serving.pci), reading: true, tone: 1});
		tile(radio_cell(3, 0, 1), {label: 'EARFCN', value: reading(serving.earfcn), reading: true, tone: 1});
		connection_tiles(data, tile, (col, width) => radio_cell(col, 1, width), widgets(data)?.temp);
		tile(radio_cell(0, 2, 2), {label: 'TAC', value: reading(serving.tac), reading: true, tone: 1});
		tile(radio_cell(2, 2, 2), {label: 'ID соты', value: reading(serving.id), reading: true, tone: 1});
		return;
	}
	tile(radio_cell(0, 0, 2),
	     {label: 'MCC MNC', value: data.modem?.operator_code || '—', reading: true, tone: 1});
	let gauges = [
		['CSQ', 'csq', metrics.csq, '0–31'],
		['RSSI', 'rssi', metrics.rssi, 'дБм'],
		['RSRP', 'rsrp', metrics.rsrp, 'дБм'],
		['SINR', 'sinr', metrics.sinr, 'дБ'],
		['RSRQ', 'rsrq', metrics.rsrq, 'дБ']
	];
	for (let i = 0; i < length(gauges); i++) {
		let [label, metric, value, unit] = gauges[i];
		let position = i + 1;
		tile(radio_cell((position % 2) * 2, int(position / 2), 2),
		     {label, gauge: metric, number: value, unit});
	}
}

const neighbor_rows = 3;

export function neighbor_pages(data) {
	return max(1, int((length(data.neighbors ?? []) + neighbor_rows - 1) / neighbor_rows));
}

function draw_neighbors(area, data, tile, page) {
	let neighbors = data.neighbors ?? [];
	let place = row => cell(area, [0, row, 4, 1], 4, neighbor_rows, 6);
	let offset = page * neighbor_rows;
	if (!length(neighbors)) {
		tile(place(0), {label: 'Соседние соты', value: 'Нет данных', tone: 1});
		return;
	}
	for (let row = 0; row < neighbor_rows && offset + row < length(neighbors); row++) {
		let found = neighbors[offset + row];
		let channel = reading(found.earfcn);
		let label = found.band ? found.band + ' · ' + channel : 'EARFCN ' + channel;
		tile(place(row), {label, value: 'PCI ' + reading(found.pci), tone: 1,
		     accent_rsrp: found.rsrp, neighbor: found, neighbor_row: row});
	}
}

const band_groups = {
	utran: ['3G', 'B'],
	eutran: ['4G', 'B'],
	ngran: ['5G', 'n']
};

function band_parts(band) {
	return match(band, /^(utran|eutran|ngran)-([0-9]+)$/);
}

export function band_choices(data) {
	let bands = filter(data.bands?.available ?? [], b => band_parts(b) != null);
	let groups = keys(band_groups);
	return sort(bands, (a, b) => {
		let left = band_parts(a), right = band_parts(b);
		return index(groups, left[1]) - index(groups, right[1]) || int(left[2]) - int(right[2]);
	});
}

export function apply_bands(data, selected) {
	let chosen = filter(band_choices(data), b => index(selected ?? [], b) >= 0);
	if (!length(chosen)) return;
	let other = filter(data.bands?.selected ?? [], b =>
		!band_parts(b) && b != 'any' && b != 'unknown' && index(data.bands?.available ?? [], b) >= 0);
	request('bands.set', [...other, ...chosen]);
}

export function extra(area, data, tile, page, offset, selected, overview_has_radio_card) {
	let items = [];
	if (page == 1) {
		radio_metrics(area, data, tile, overview_has_radio_card);
		return;
	} else if (page >= 4) {
		draw_neighbors(area, data, tile, page - 4);
		return;
	} else if (page == 2) {
		if (data.modem?.connection_owner == 'web') {
			let tele = widgets(data) ?? {};
			tile(cell(area, [0,0,4,2]), {label:'Текущий диапазон', value:tele.ca || tele.band || '—', tone:1});
			tile(cell(area, [0,2,4,1]), {label:'Выбор диапазонов', value:'5gmodem Web', tone:1});
			return;
		}
		let rows = band_choices(data);
		let current = selected ?? data.bands?.selected ?? [];
		for (let i = 0; i < 12 && i + offset < length(rows); i++) {
			let band = rows[offset + i];
			let [, group, number] = band_parts(band);
			let [generation, prefix] = band_groups[group];
			let enabled = index(current, band) >= 0;
			tile(cell(area, [i%4,int(i/4),1,1]),
			     {value: prefix + number, label: generation + (enabled ? ' · Вкл.' : ' · Выкл.'),
			      value_first: true, reading: true, tone: enabled ? 2 : 1, muted: !enabled});
		}
		if (!length(rows)) push(items, [[0,0,4,2], 'Диапазоны', data.error || 'Ожидание данных']);
		push(items, [[0,3,1,1], '↑', ''], [[1,3,1,1], '↓', ''], [[2,3,1,1], 'Все', ''], [[3,3,1,1], 'Применить', '']);
	}
	for (let item in items)
		tile(cell(area, item[0]), {label:item[1], value:item[2], wrap:item[1] == 'IPv6', tone:1});
}

export function extra_hit(area, x, y) {
	for (let i = 0; i < 16; i++) {
		let rect = cell(area, [i%4,int(i/4),1,1]);
		if (x >= rect.x && x < rect.x + rect.w && y >= rect.y && y < rect.y + rect.h) return i;
	}
	return -1;
}
