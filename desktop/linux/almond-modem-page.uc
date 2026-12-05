'use strict';

import * as fs from 'fs';

const dir = '/run/5gmodem-lcd/';
const cells = {
	status: [0, 0, 2, 1], operator: [2, 0, 2, 1],
	rsrp: [0, 1, 1, 1], rsrq: [1, 1, 1, 1], sinr: [2, 1, 1, 1], signal: [3, 1, 1, 1],
	ip: [0, 2, 2, 1], duration: [2, 2, 2, 1],
	apn: [0, 3, 1, 1], metric: [1, 3, 1, 1], toggle: [2, 3, 2, 1]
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
		apn: data.apn, conn_time: data.link?.seconds
	};
}

function box(Cards, area, item) {
	return Cards.cell(area, cells[item], 4, 4, 5);
}

function duration(seconds) {
	if (seconds == null) return '—';
	return sprintf('%02d:%02d:%02d', int(seconds / 3600), int(seconds / 60) % 60, seconds % 60);
}

function reading(value, unit) {
	return value == null ? '—' : sprintf('%d%s', int(value), unit ?? '');
}

export function draw(Cards, area, data, tile, logo) {
	let modem = data.modem ?? {}, metrics = data.metrics ?? {}, link = data.link ?? {};
	let state_text = data.error || (data.busy ? 'Дозвон…' :
		modem.sim_state == 'absent' ? 'Ожидание SIM' : states[modem.state] ?? 'Ожидание модема');
	let mobile = link.interface, wire = null, mobile_route = null;
	for (let route in data.routes ?? []) {
		if (route.family != 4) continue;
		if (route.device == mobile) mobile_route = route;
		else if (!wire || route.metric < wire.metric) wire = route;
	}
	let primary = mobile_route && (!wire || mobile_route.metric < wire.metric);
	let name = modem.name ? split(modem.name, ' Snapdragon ')[0] : 'USB-модем не обнаружен';
	let models = {
		status: {label: name, value: state_text, icon: 'modem', tone: modem.state == 'connected' ? 2 : 1},
		operator: {label: modem.operator ?? '—', value: modem.mode ?? '', icon: 'modem', tone: 1},
		rsrp: {label: 'RSRP', value: reading(metrics.rsrp), note: 'дБм', icon: 'signal', reading: true, tone: 1},
		rsrq: {label: 'RSRQ', value: reading(metrics.rsrq), note: 'дБ', icon: 'signal', reading: true, tone: 1},
		sinr: {label: 'SINR', value: reading(metrics.sinr), note: 'дБ', icon: 'signal', reading: true, tone: 1},
		signal: {label: 'Сигнал', value: reading(modem.signal, '%'), icon: 'signal', reading: true, tone: 2},
		ip: {label: 'IP модема', value: link.ipv4 ?? link.ipv6 ?? '—', icon: 'network', tone: 1},
		duration: {label: 'Время соединения', value: duration(link.seconds), icon: 'clock', tone: 1},
		apn: {label: 'APN', value: data.apn || 'Авто', icon: 'settings', tone: 1},
		metric: {label: 'Метрика', value: sprintf('%d', data.metric ?? 700), icon: 'network', tone: 1},
		toggle: {label: data.enabled === false ? 'Подключить' : 'Отключить', icon: 'modem', tone: data.enabled === false ? 2 : 3,
		         value: primary ? 'Мобильный — основной' : wire ? 'Основной: ' + wire.device : state_text}
	};
	for (let item in cells) tile(box(Cards, area, item), models[item], item, modem.operator_code);
	if (logo) logo(modem.operator_code, box(Cards, area, 'operator'));
}

export function action(Cards, area, x, y) {
	for (let item in ['apn', 'metric', 'toggle']) {
		let hit = box(Cards, area, item);
		if (x >= hit.x && x < hit.x + hit.w && y >= hit.y && y < hit.y + hit.h) return item;
	}
	return null;
}

export function request(action, value) {
	let file = dir + 'request.json';
	if (fs.writefile(file + '.new', sprintf('%J', {action, value})))
		fs.rename(file + '.new', file);
}

export function sms() {
	try { return json(fs.readfile(dir + 'sms.json')) ?? []; }
	catch (error) { return []; }
}

export function sms_revision() {
	return fs.stat(dir + 'sms.json')?.mtime ?? 0;
}

export function extra(Cards, area, data, tile, page, offset, selected) {
	let modem = data.modem ?? {}, metrics = data.metrics ?? {}, link = data.link ?? {};
	let items = [];
	if (page == 1) {
		items = [
			[[0,0,2,1], 'RSRP', reading(metrics.rsrp, ' дБм')],
			[[2,0,2,1], 'RSRQ', reading(metrics.rsrq, ' дБ')],
			[[0,1,2,1], 'SINR', reading(metrics.sinr, ' дБ')],
			[[2,1,2,1], 'RSSI', reading(metrics.rssi, ' дБм')],
			[[0,2,2,1], 'IPv4', link.ipv4 ?? '—'],
			[[2,2,2,1], 'IPv6', link.ipv6 ?? '—'],
			[[0,3,2,1], 'Режим', modem.mode ?? '—'],
			[[2,3,2,1], 'Интерфейс', link.interface ?? '—']
		];
	} else if (page == 2) {
		let rows = sms();
		if (selected != null && rows[selected]) {
			let row = rows[selected], lines = [];
			let text = row.text || '—';
			for (let i = 0; i < length(text) && i < 432; i += 36)
				push(lines, [substr(text, i, 36), '']);
			tile(Cards.cell(area, [0,0,4,4], 4, 4, 5),
			     {label: row.number || 'SMS', value: row.time, rows: lines, icon: 'info', tone: 1});
			return;
		}
		for (let i = 0; i < 3 && i + offset < length(rows); i++) {
			let row = rows[offset + i];
			push(items, [[0,i,4,1], row.number || 'SMS', row.text || '—']);
		}
		if (!length(rows)) push(items, [[0,0,4,2], 'Входящие', data.error || 'Сообщений нет']);
		push(items, [[0,3,1,1], 'Обновить', ''], [[1,3,1,1], '↑', ''], [[2,3,1,1], '↓', ''],
		           [[3,3,1,1], 'Всего', '' + length(rows)]);
	} else if (page == 3) {
		let rows = data.bands?.available ?? [];
		let current = selected ?? data.bands?.selected ?? [];
		for (let i = 0; i < 12 && i + offset < length(rows); i++) {
			let band = rows[offset + i];
			let name = replace(replace(replace(band, 'eutran-', 'B'), 'utran-', 'U'), 'ngran-', 'n');
			push(items, [[i%4,int(i/4),1,1], name, index(current, band) >= 0 ? '✓' : '—']);
		}
		if (!length(rows)) push(items, [[0,0,4,2], 'Диапазоны', data.error || 'Ожидание данных']);
		push(items, [[0,3,1,1], '↑', ''], [[1,3,1,1], '↓', ''], [[2,3,1,1], 'Все', ''], [[3,3,1,1], 'Применить', '']);
	}
	for (let item in items)
		tile(Cards.cell(area, item[0], 4, 4, 5), {label:item[1], value:item[2], icon:'info', tone:1});
}

export function extra_hit(Cards, area, x, y) {
	for (let i = 0; i < 16; i++) {
		let rect = Cards.cell(area, [i%4,int(i/4),1,1], 4, 4, 5);
		if (x >= rect.x && x < rect.x + rect.w && y >= rect.y && y < rect.y + rect.h) return i;
	}
	return -1;
}
