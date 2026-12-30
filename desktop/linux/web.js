'use strict';

(() => {
    const byId = id => document.getElementById(id);
    const root = document.documentElement;
    const device = root.dataset.mode === 'stick';
    const form = byId('login');
    const storage = 'modem-web-token';
    let token = sessionStorage.getItem(storage);
    const stick = device || sessionStorage.getItem('modem-peer') === '1';
    if (stick) root.dataset.mode = 'stick';
    const home = '/detail';
    const legacy = '/cgi-bin/luci/admin/modem/5gmodem/';
    const pages = new Set(Array.from(document.querySelectorAll('#sections a'), a => a.pathname));
    function pageUrl(value) {
        if (!value) return null;
        try {
            const url = new URL(value, location.origin);
            if (url.origin !== location.origin) return null;
            const path = url.pathname.startsWith(legacy) ? '/' + url.pathname.slice(legacy.length) : url.pathname;
            if (pages.has(path)) return path + url.search + url.hash;
        } catch (_) { /* no matching application page */ }
        return null;
    }
    const sections = byId('sections');
    const style = byId('menu-style');
    const menuKey = '5gmodem.web.menu';
    function setMenuStyle(icons) {
        sections.classList.toggle('icons', icons);
        style.setAttribute('aria-expanded', String(!icons));
        style.title = icons ? 'Развернуть названия разделов' : 'Свернуть меню до значков';
        style.setAttribute('aria-label', style.title);
    }
    try { setMenuStyle(localStorage.getItem(menuKey) !== 'text'); } catch (_) {}
    style.onclick = () => {
        const icons = !sections.classList.contains('icons');
        setMenuStyle(icons);
        try { localStorage.setItem(menuKey, icons ? 'icons' : 'text'); } catch (_) {}
    };
    window.addEventListener('storage', e => {
        if (e.key === menuKey || e.key === null) setMenuStyle(e.newValue !== 'text');
    });
    const access = fetch('/access').then(res => res.json());
    const theme = matchMedia('(prefers-color-scheme: dark)');
    const setTheme = () => root.dataset.darkmode = String(theme.matches);
    setTheme();
    theme.addEventListener('change', setTheme);

    const post = (url, data, signal) => fetch(url, {
        signal,
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data), credentials: 'omit'
    });
    function clear() {
        sessionStorage.removeItem(storage);
        // Preserve layout preferences across logins, never reuse cached messages.
        for (const key of Object.keys(localStorage)) {
            if (/^(sms|5gm-sms|5gmodem[.-]sms|tg-sms)/i.test(key)) localStorage.removeItem(key);
        }
    }
    function expired() {
        clear();
        location.replace('/');
    }
    window.addEventListener('pageshow', event => { if (event.persisted) location.reload(); });
    byId('leave').onclick = () => {
        sessionStorage.removeItem('modem-peer');
        clear();
        byId('app').hidden = true;
        post('/logout', {token}).finally(() => location.replace('/'));
    };
    async function settings(ui) {
        const view = document.createElement('div');
        view.className = 'tg-set';
        const response = await post('/widgets', {token});
        if (response.status === 401) return expired();
        if (response.status === 403) {
            view.textContent = 'Откройте 5gmodem Web из меню приложений компьютера или войдите на стике как администратор.';
            return view;
        }
        if (!response.ok) throw new Error();
        const {config, choices, presets, services, stick: onDevice} = await response.json();
        view.textContent = '';
        function add(parent, tag, text, cls) {
            const node = document.createElement(tag);
            if (cls) node.className = cls;
            if (text) node.textContent = text;
            parent.appendChild(node);
            return node;
        }
        const head = add(view, 'div', '', 'web-setting-head');
        add(head, 'h2', 'Настройки');
        const status = add(head, 'span', onDevice ? 'На модеме' : 'На компьютере');
        status.setAttribute('role', 'status');
        const look = add(view, 'div', '', 'tg-set-sec web-look');
        look.dataset.tgset = 'look';
        const tiles = add(look, 'div', '', 'cbi-section-node');
        const layout = add(view, 'div', '', 'web-settings');
        if (!device) {
            const lan = await post('/lan-panel', {token}).catch(() => null);
            if (lan && lan.ok) {
                const card = add(layout, 'section', '', 'web-update');
                add(card, 'strong', 'Роутеры в локальной сети');
                const fields = add(card, 'form', '', 'tg-modem-account');
                add(fields, 'small', 'На роутере откройте Настройки → Телеметрия, разрешите управление по LAN и получите код привязки.');
                const address = add(fields, 'input');
                address.placeholder = 'IP роутера';
                const code = add(fields, 'input');
                code.placeholder = 'Одноразовый код';
                code.autocomplete = 'off';
                address.required = code.required = true;
                const submit = add(fields, 'button', 'Добавить роутер', 'cbi-button cbi-button-action');
                const msg = add(card, 'small');
                msg.setAttribute('role', 'status');
                async function change(body, button) {
                    button.disabled = true;
                    try {
                        const reply = await post('/lan-panel', {token, ...body});
                        if (!reply.ok) throw new Error();
                        code.value = '';
                        location.reload();
                    } catch (_) {
                        msg.textContent = 'Проверьте адрес роутера, доступ по LAN и срок действия кода.';
                        button.disabled = false;
                    }
                }
                fields.onsubmit = e => {
                    e.preventDefault();
                    change({address: address.value.trim(), code: code.value}, submit);
                };
                for (const ip of await lan.json()) {
                    const remove = add(card, 'button', 'Забыть ' + ip, 'cbi-button web-private');
                    remove.type = 'button';
                    remove.onclick = () => change({address: ip, forget: true}, remove);
                }
            }
            const card = add(layout, 'section', '', 'web-update');
            add(card, 'strong', 'Обновления 5gmodem Web');
            const fields = add(card, 'div', '', 'web-fields');
            const version = add(fields, 'div');
            const message = add(fields, 'small', 'Проверка версии…');
            message.setAttribute('role', 'status');
            const progress = add(fields, 'progress');
            progress.hidden = true;
            const notes = add(fields, 'div', '', 'web-release-notes');
            const button = add(fields, 'button', 'Проверить обновления');
            button.type = 'button';
            button.disabled = true;
            const errors = {
                io: 'Не удалось получить или сохранить обновление. Проверьте подключение и доступ к папке программы.',
                dependency: 'Для проверки подписи установите пакет Python cryptography.',
                space: 'Недостаточно места для распаковки обновления.',
                invalid: 'Не удалось проверить подпись или содержимое обновления. Установка отменена.'
            };
            async function request(action, expected) {
                button.disabled = true;
                try {
                    const reply = await post('/web-update', {token, action, version:expected});
                    if (reply.status === 401) return expired();
                    if (!reply.ok) throw new Error();
                    if (action === 'restart') {
                        message.textContent = 'Перезапуск 5gmodem Web…';
                        clear();
                        for (let i = 0; i < 30; i++) {
                            await new Promise(resolve => setTimeout(resolve, 1000));
                            if (await fetch('/access', {cache:'no-store'}).then(r => r.ok, () => false)) {
                                location.reload();
                                return;
                            }
                        }
                        message.textContent = 'Запустите 5gmodem Web ещё раз.';
                        return;
                    }
                    const state = await reply.json();
                    const stage = state.stage;
                    const busy = ['checking','download','verify'].includes(stage);
                    const install = stage === 'available' && state.portable;
                    version.textContent = 'Установлено ' + state.current;
                    notes.textContent = state.notes || '';
                    notes.hidden = !state.notes;
                    progress.hidden = stage !== 'download';
                    if (!progress.hidden) {
                        progress.max = state.total;
                        if (state.received) progress.value = state.received;
                        else progress.removeAttribute('value');
                    }
                    const available = 'Доступна версия ' + state.latest + '.';
                    message.textContent = ({
                        idle: 'Обновления ещё не проверялись.',
                        checking: 'Проверка обновлений…',
                        available: install ? available : available + ' Для установки откройте переносимую сборку на этом компьютере.',
                        current: 'Установлена последняя версия.',
                        download: state.received ? 'Скачивание ' + Math.floor(state.received / 1024) + ' из ' +
                            Math.ceil(state.total / 1024) + ' КБ' : 'Подключение к GitHub…',
                        verify: 'Проверка и распаковка…',
                        ready: 'Версия ' + state.latest + ' готова. После перезапуска потребуется войти снова.',
                        error: errors[state.error]
                    })[stage] || 'Не удалось проверить обновление.';
                    button.textContent = stage === 'ready' ? 'Перезапустить' :
                        install ? 'Установить ' + state.latest : busy ? 'Подождите…' : 'Проверить обновления';
                    button.disabled = busy;
                    button.onclick = () => request(stage === 'ready' ? 'restart' : install ? 'install' : 'check', state.latest);
                    if (busy) setTimeout(() => { if (card.isConnected) request('status'); }, 700);
                } catch (_) {
                    message.textContent = 'Не удалось получить состояние обновления.';
                    button.textContent = 'Повторить';
                    button.disabled = false;
                    button.onclick = () => request('status');
                }
            }
            request('status');
        }
        if (!device && (await access).netmode) {
            const card = add(layout, 'section', '', 'web-update');
            add(card, 'strong', 'Режим сети USB');
            const fields = add(card, 'div', '', 'web-fields');
            const row = add(fields, 'label', 'Режим');
            const select = add(row, 'select');
            for (const [value, title] of [['nat', 'Маршрутизатор (NAT)'], ['bridge', 'Мост (IP Passthrough)']]) {
                const option = add(select, 'option', title);
                option.value = value;
            }
            const message = add(fields, 'small', 'Загрузка режима…');
            message.setAttribute('role', 'status');
            const button = add(fields, 'button', 'Применить');
            button.type = 'button';
            button.disabled = true;
            let active = '', busy = false, attempts = 0;
            const label = mode => mode === 'bridge' ? 'Мост (IP Passthrough)' : 'Маршрутизатор (NAT)';
            const sync = () => {
                select.disabled = busy || !active;
                button.disabled = busy || (!!active && select.value === active);
                button.textContent = active ? 'Применить' : 'Проверить режим';
            };
            select.onchange = sync;
            const pollStatus = delay => setTimeout(() => {
                if (card.isConnected) request();
            }, delay);
            async function request(mode) {
                busy = true;
                sync();
                const controller = new AbortController();
                const timer = setTimeout(() => controller.abort(), 8000);
                try {
                    const reply = await post('/network-mode', mode ? {token, mode} : {token}, controller.signal);
                    if (reply.status === 401) return expired();
                    if (mode && (reply.status === 409 || reply.status === 503)) {
                        busy = false;
                        message.textContent = reply.status === 409
                            ? 'Нужен один модем ModemManager. Дождитесь окончания сравнения сот или смены режима.'
                            : 'Данные модема устарели. Повторите после обновления.';
                        return;
                    }
                    if (!reply.ok) throw new Error();
                    const state = await reply.json();
                    attempts = 0;
                    busy = state.state === 'running';
                    if (!busy && state.mode) select.value = active = state.mode;
                    message.textContent = busy
                        ? 'Применяется ' + label(state.target || state.mode) + '…'
                        : state.state === 'error' && state.error
                            ? 'Ошибка: ' + state.error
                            : 'Активный режим: ' + label(active) + '. При переключении связь по USB может прерваться.';
                    if (busy) pollStatus(700);
                } catch (_) {
                    // A lost response can mean the mode has already changed. Never replay a write.
                    active = '';
                    busy = ++attempts <= 12;
                    message.textContent = busy ? 'Ожидание подключения по USB…'
                        : 'Связь прервана. После подключения проверьте режим.';
                    if (busy) pollStatus(Math.min(5000, attempts * 1000));
                } finally {
                    clearTimeout(timer);
                    sync();
                }
            }
            button.onclick = () => {
                attempts = 0;
                request(active ? select.value : undefined);
            };
            request();
        }
        const alignmentLink = sections.querySelector('[data-web-page="align"]');
        const rank = () => ui.rank(config.netpri_rank);
        const animator = ui.animate(rank);
        let queue = Promise.resolve(), seq = 0;
        function save() {
            const num = ++seq;
            const update = JSON.parse(JSON.stringify(config));
            status.textContent = 'Сохранение…';
            queue = queue.then(async () => {
                const reply = await post('/widgets', {token, config: update});
                if (reply.status === 401) return expired();
                if (!reply.ok) throw new Error();
                alignmentLink.hidden = update.align_enabled !== '1';
                if (num === seq) status.textContent = onDevice ? 'Сохранено на модеме' : 'Сохранено на компьютере';
            }).catch(() => {
                if (num === seq) status.textContent = 'Не сохранено. Проверьте адреса и соединение.';
            });
        }
        const groups = {};
        ui.options((key, kind, title, tip) => {
            const tile = add(tiles, 'div', '', 'cbi-value');
            tile.dataset.name = key;
            const label = add(tile, 'label', title, 'cbi-value-title');
            const fields = add(tile, 'div', '', 'cbi-value-field');
            const box = add(fields, 'input', '', 'cbi-checkbox');
            box.type = 'checkbox';
            box.name = box.id = label.htmlFor = key;
            const panel = add(layout, 'section');
            add(panel, 'strong', title);
            groups[kind] = add(panel, 'div', '', 'web-fields');
            function sync() {
                box.checked = config[key] === '1';
                tile.classList.toggle('tg-wtile-off', !box.checked);
                panel.hidden = !box.checked;
            }
            box.onchange = () => {
                config[key] = box.checked ? '1' : '0';
                sync();
                save();
            };
            sync();
            fields.appendChild(ui.preview(kind, tip, rank()));
        });
        function refresh() {
            const dark = ui.dark(), current = rank();
            tiles.querySelectorAll('.tg-wprev').forEach(el => {
                const pv = ui.preview(el.dataset.wprev, el.title, current);
                pv.classList.toggle('netpri-dark', dark);
                el.replaceWith(pv);
            });
        }
        function select(parent, options, value, title) {
            const el = add(parent, 'select');
            el.setAttribute('aria-label', title);
            Object.entries(options).forEach(([v, name]) => el.add(new Option(name, v)));
            el.value = value;
            return el;
        }
        function field(parent, key, title) {
            const label = add(parent, 'label');
            add(label, 'span', title);
            const el = select(label, choices[key], config[key], title);
            el.name = key;
            el.onchange = () => {
                config[key] = el.value;
                if (key === 'netpri_rank') { refresh(); redrawInterfaces(); }
                if (key === 'speedtest_url' && el.value === 'internetometer') {
                    config.speedtest_up_url = el.value;
                    view.querySelector('[name=speedtest_up_url]').value = el.value;
                }
                save();
            };
        }
        const routes = groups.netpri;
        field(routes, 'netpri_rank', 'Фон карточек');
        add(routes, 'small', onDevice ? 'Показывать маршрут мобильной сети.' :
            'Менять приоритет можно на странице «Сеть» для активных подключений NetworkManager.');
        // Use the Network page's renderer and the same per-interface preferences.
        // On a self-hosted stick there is only one non-configurable uplink.
        let redrawInterfaces = () => {};
        if (!onDevice) {
            const panel = add(routes, 'div', 'Загрузка интерфейсов…', 'web-interfaces');
            const loadInterfaces = async () => {
                const netpri = await L.require('view.modem5g.netpri');
                const {field, cards, setRank} = await netpri.visibilityCards(rank());
                redrawInterfaces = () => setRank(rank());
                redrawInterfaces();
                panel.replaceChildren(field || 'Интерфейсы не найдены.');
                for (const {input, iface} of cards) {
                    input.onchange = async () => {
                        const checked = input.checked;
                        input.disabled = true;
                        const num = ++seq;
                        status.textContent = 'Сохранение…';
                        try {
                            const reply = await netpri.setCardVisible(iface, checked);
                            if (!reply || reply.code) throw new Error();
                            if (seq === num) status.textContent = 'Сохранено на компьютере';
                        } catch (_) {
                            input.checked = !checked;
                            if (seq === num) status.textContent = 'Не удалось сохранить видимость интерфейса';
                        } finally {
                            input.disabled = false;
                        }
                    };
                }
            };
            loadInterfaces().catch(() => { panel.textContent = 'Не удалось загрузить интерфейсы.'; });
        }
        const controls = groups.services;
        Object.entries(services).forEach(([key, title]) => {
            const line = add(controls, 'label', '', 'web-check');
            const check = add(line, 'input');
            check.type = 'checkbox';
            check.name = key;
            check.checked = config.services.includes(key);
            line.append(ui.serviceIcon(key));
            add(line, 'span', title);
            check.onchange = () => {
                config.services = config.services.filter(v => v !== key);
                if (check.checked) config.services.push(key);
                save();
            };
        });
        add(controls, 'small', 'Карточки показывают состояние служб на этом устройстве.');
        const checks = groups.status;
        const hosts = add(checks, 'div', '', 'web-hosts');
        const predefined = select(checks, {'':'Выберите сервис', ...presets}, '', 'Готовые проверки');
        predefined.className = 'web-presets';
        predefined.onchange = () => {
            if (predefined.value) {
                host.value = predefined.value;
                form.requestSubmit();
                predefined.value = '';
            }
        };
        const form = add(checks, 'form', '', 'web-ping');
        const host = add(form, 'input');
        host.required = true;
        host.maxLength = 253;
        host.placeholder = 'Домен или IPv4';
        host.setAttribute('aria-label', host.placeholder);
        const plus = add(form, 'button', 'Добавить');
        const modes = {click:'По нажатию', 30:'30 секунд', 60:'1 минута', 300:'5 минут'};
        function rows() {
            hosts.replaceChildren();
            plus.disabled = predefined.disabled = config.pings.length >= 10;
            for (const opt of predefined.options) opt.disabled = config.pings.some(p => p.host === opt.value);
            config.pings.forEach((p, index) => {
                const row = add(hosts, 'div', '', 'tg-wl-row');
                row.append(ui.pingIcon(p.host));
                add(row, 'span', p.host, 'web-private');
                const interval = select(row, modes, p.mode, 'Интервал для ' + p.host);
                interval.onchange = () => { p.mode = interval.value; save(); };
                const del = ui.removeButton(() => { config.pings.splice(index, 1); rows(); save(); });
                row.appendChild(del);
                del.setAttribute('aria-label', 'Убрать ' + p.host);
            });
        }
        host.oninput = () => host.setCustomValidity('');
        form.onsubmit = ev => {
            ev.preventDefault();
            const value = host.value.trim().toLowerCase();
            if (!/^[a-z0-9][a-z0-9.-]*[a-z0-9]$/.test(value) || !value.includes('.') || value.includes('..')
                || config.pings.some(p => p.host === value) || config.pings.length >= 10) {
                host.setCustomValidity('Укажите новый домен или публичный IPv4 без протокола и порта.');
                host.reportValidity();
                return;
            }
            config.pings.push({host: value, mode:'click'});
            host.value = '';
            rows();
            save();
        };
        rows();
        add(checks, 'small', 'Если ICMP недоступен, проверяем HTTPS. Периодические проверки работают на странице «Сеть».');
        const speed = groups.speedtest;
        field(speed, 'speedtest_mode', 'Режим теста скорости');
        add(speed, 'small', 'Полный — по 15 секунд на приём и передачу. Расход трафика может быть большим. Быстрый — до 25 МБ на приём и 4 МБ на передачу, до 12 секунд в каждую сторону.');
        field(speed, 'speedtest_url', '↓ Источник загрузки');
        field(speed, 'speedtest_up_url', '↑ Сервер отдачи');
        const external = add(layout, 'section');
        const title = add(external, 'label', '', 'web-toggle');
        const enabled = add(title, 'input');
        enabled.type = 'checkbox';
        enabled.name = 'extip_enabled';
        enabled.checked = config.extip_enabled === '1';
        add(title, 'strong', 'Внешний IP и страна');
        const ip = add(external, 'div', '', 'web-fields');
        ip.hidden = !enabled.checked;
        enabled.onchange = () => {
            config.extip_enabled = enabled.checked ? '1' : '0';
            ip.hidden = !enabled.checked;
            save();
        };
        field(ip, 'extip_url', 'Адрес IPv4');
        field(ip, 'extip_cc_url', 'Если страна не указана');
        field(ip, 'extip_ttl', 'Обновление');
        const show = add(ip, 'label', '', 'web-check');
        const box = add(show, 'input');
        box.type = 'checkbox';
        box.checked = config.extip_in_netpri === '1';
        box.onchange = () => { config.extip_in_netpri = box.checked ? '1' : '0'; save(); };
        add(show, 'span', 'Показывать в приоритетах');
        add(ip, 'small', 'Внешний сервис получает проверяемый IP. При наличии IPv6 его адрес проверяет ipify.');
        if (choices.extip_cc_url.local) {
            add(ip, 'small', 'Локальная база IPFire Location · CC BY-SA 4.0. Для определения страны адрес никуда не отправляется.');
        }
        const tele = add(layout, 'section', '', 'web-tele');
        tele.id = 'tele';
        const advanced = add(layout, 'section');
        add(advanced, 'strong', 'Продвинутые настройки');
        const tools = add(advanced, 'div', '', 'web-fields');
        const alignment = add(tools, 'label', '', 'web-check');
        const showAlign = add(alignment, 'input');
        showAlign.type = 'checkbox';
        showAlign.name = 'align_enabled';
        showAlign.checked = config.align_enabled === '1';
        alignmentLink.hidden = !showAlign.checked;
        add(alignment, 'span', alignmentLink.textContent);
        add(tools, 'small', 'Показывать вкладку с графиком сигнала и звуковой подсказкой для настройки внешней антенны.');
        showAlign.onchange = () => {
            config.align_enabled = showAlign.checked ? '1' : '0';
            save();
        };
        if (!device) {
            const panel = add(layout, 'section');
            add(panel, 'strong', 'Доступ к 5gmodem Web');
            const option = await access;
            add(panel, 'small', option.mode === 'password'
                ? 'Пароль защищает вход в Web, включая доступ к привязанным модемам.'
                : option.lan ? 'Вход без пароля. Все, кто может открыть Web в локальной сети, могут читать SMS и управлять модемами.'
                : 'Вход без пароля. Любой пользователь этого компьютера может читать SMS и управлять модемами.');
            const fields = add(panel, 'form', '', 'web-fields access-fields');
            function secret(title, current) {
                const input = add(fields, 'input');
                input.placeholder = title;
                input.type = 'password';
                input.maxLength = 512;
                input.autocomplete = current ? 'current-password' : 'new-password';
                input.setAttribute('aria-label', title);
                return input;
            }
            const old = option.mode === 'password' ? secret('Текущий пароль', true) : null;
            const first = secret('Новый пароль'), second = secret('Повторите пароль');
            const submit = add(fields, 'button', old ? 'Изменить пароль' : 'Задать пароль');
            if (old) add(fields, 'small', 'Чтобы отключить пароль, введите текущий и оставьте оба новых поля пустыми.');
            fields.onsubmit = async ev => {
                ev.preventDefault();
                if (first.value !== second.value || (!old && !first.value)) {
                    status.textContent = 'Проверьте новый пароль и его подтверждение.';
                    return;
                }
                if (!first.value && !confirm('Разрешить вход в Web, чтение SMS и управление модемами без пароля?')) return;
                submit.disabled = true;
                try {
                    const reply = await post('/password', {token, old:old?.value || '', password:first.value});
                    if (reply.ok) {
                        sessionStorage.setItem(storage, (await reply.json()).token);
                        location.reload();
                    } else status.textContent = reply.status === 401 ? 'Проверьте текущий пароль.' : 'Не удалось сохранить пароль.';
                } finally { submit.disabled = false; }
            };
        }
        try {
            const reply = await post('/telemetry', {token});
            if (reply.status === 401) return expired();
            if (!reply.ok) throw new Error();
            telemetrySettings(await reply.json());
            if (!device && ui.usb && !(await access).windows) {
                const node = await ui.usb.server(async (action, id) => {
                    const reply = await post('/usb-api', {token, action, id});
                    if (!reply.ok) throw new Error();
                    return reply.json();
                }, (await access).mode === 'open');
                if (node) {
                    node.style.marginTop = '14px';
                    tele.append(node);
                    if (location.hash === '#tele') {
                        requestAnimationFrame(() => node.scrollIntoView({block: 'center'}));
                    }
                }
            }
        } catch (_) {
            tele.textContent = 'Не удалось прочитать настройки телеметрии.';
        }
        function telemetrySettings(state) {
            const inputs = {};
            const top = add(tele, 'label', '', 'web-toggle');
            const enabled = add(top, 'input');
            enabled.type = 'checkbox';
            inputs.enabled = enabled;
            add(top, 'strong', 'Телеметрия');
            const body = add(tele, 'div', '', 'web-fields');
            const path = add(body, 'small', 'Снимок активного модема каждые 10 секунд');
            add(path, 'code', state.path);
            if (onDevice) add(body, 'small', 'На стике используются текущие данные открытой страницы «Сеть».');
            function checkbox(parent, key, title) {
                const label = add(parent, 'label', '', 'web-check');
                const input = add(label, 'input');
                input.type = 'checkbox';
                add(label, 'span', title);
                inputs[key] = input;
            }
            checkbox(body, 'http', 'Публиковать по HTTP без пароля');
            const url = add(body, 'small', 'Доступно всем, кто может подключиться к этому серверу.');
            add(url, 'code', location.origin + state.http_path);
            const fields = add(body, 'div', '', 'web-fields');
            add(fields, 'strong', 'Добавлять в снимок');
            checkbox(fields, 'publish_ip', 'IP-адреса подключения');
            checkbox(fields, 'publish_phone', 'Номер телефона SIM');
            checkbox(fields, 'publish_gps', 'Координаты включённого GPS');
            const broker = add(body, 'details');
            add(broker, 'summary', 'MQTT и Home Assistant');
            const mqtt = add(broker, 'div', '', 'web-fields');
            const result = add(tele, 'small');
            result.setAttribute('role', 'status');
            let discovery, mq;
            if (state.mqtt_available || state.config.mqtt) {
                mq = add(mqtt, 'small');
                add(mqtt, 'small', 'Подключение без TLS. Используйте доверенную локальную сеть.');
                for (const [key, title, type] of [
                    ['mqtt_host', 'Брокер'], ['mqtt_port', 'Порт', 'number'], ['mqtt_user', 'Пользователь'],
                    ['mqtt_pass', 'Пароль', 'password'], ['name', 'Устройство'], ['mqtt_topic', 'Тема']
                ]) {
                    const line = add(mqtt, 'label');
                    add(line, 'span', title);
                    const input = inputs[key] = add(line, 'input');
                    input.type = type || 'text';
                    input.autocomplete = type === 'password' ? 'new-password' : 'off';
                    input.maxLength = 256;
                    if (type === 'number') { input.min = 1; input.max = 65535; }
                }
                checkbox(mqtt, 'mqtt', 'Отправлять через MQTT');
                discovery = add(mqtt, 'button', 'Объявить в Home Assistant');
                discovery.type = 'button';
                discovery.onclick = () => update({discover:true});
            }
            if (!state.mqtt_available) {
                add(mqtt, 'small', 'Для MQTT установите python3-paho-mqtt и перезапустите 5gmodem Web.');
            }
            function sync() {
                const cfg = state.config;
                body.hidden = !cfg.enabled;
                url.hidden = !cfg.http;
                for (const [key, input] of Object.entries(inputs)) {
                    if (input.type === 'checkbox') input.checked = cfg[key];
                    else if (key === 'mqtt_pass') {
                        input.value = '';
                        input.placeholder = state.password ? 'Сохранён' : '';
                    } else input.value = cfg[key];
                }
                if (mq) {
                    inputs.mqtt.disabled = !cfg.mqtt && (!cfg.mqtt_host || !state.mqtt_available);
                    discovery.disabled = !cfg.mqtt || !state.mqtt_available || state.mqtt_status === 'sending';
                    mq.textContent = {ok:'Опубликовано', failed:'Не удалось отправить', sending:'Отправка…'}[state.mqtt_status] || '';
                }
                result.textContent = state.file_error ? 'Не удалось записать файл телеметрии.' : '';
            }
            async function update(data) {
                for (const field of tele.querySelectorAll('input, button')) field.disabled = true;
                try {
                    const response = await post('/telemetry', {token, ...data});
                    if (response.status === 401) return expired();
                    if (!response.ok) throw new Error();
                    state = await response.json();
                    if (data.config) status.textContent = 'Сохранено';
                } catch (_) {
                    status.textContent = 'Проверьте параметры телеметрии и соединение.';
                } finally {
                    for (const field of tele.querySelectorAll('input, button')) field.disabled = false;
                    sync();
                }
                if (state.mqtt_status === 'sending') {
                    setTimeout(() => { if (tele.isConnected && !enabled.disabled) update({}); }, 1500);
                }
            }
            for (const [key, field] of Object.entries(inputs)) {
                field.name = 'tele_' + key;
                field.onchange = () => update({config:{[key]:field.type === 'checkbox' ? field.checked :
                    field.type === 'number' ? Number(field.value) : field.value}});
            }
            sync();
        }
        animator.root = view;
        window.requestAnimationFrame(() => { refresh(); animator.kick(); });
        window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => window.requestAnimationFrame(refresh));
        return view;
    }
    function start() {
        sessionStorage.setItem(storage, token);
        byId('gate').hidden = true;
        byId('app').hidden = false;
        const name = root.dataset.page;
        if (name === 'diagnostics' && !device) {
            window.desktopModemAccount = async function(pairs) {
                const info = await post('/usb-panel', {token}).then(r => r.ok ? r.json() : {}).catch(() => ({}));
                const usb = !!info.path;
                if (!usb && !(await access).peer && !stick) return null;
                const launch = async () => {
                    const r = await post('/usb-panel', {token, path: info.path, launch: true});
                    if (!r.ok) throw new Error();
                    return r.json();
                };
                if (info.router) return pairs.client(info, async data => {
                    const reply = await post('/usb-panel', {token, path: info.path, ...data});
                    if (!reply.ok) throw new Error();
                    const result = await reply.json();
                    clear();
                    sessionStorage.setItem(storage, result.token);
                    location.reload();
                }, info.lan ? null : launch);
                if (info.panelOnly) return pairs.webButton(launch);
                const panel = document.createElement('form');
                panel.className = 'tg-modem-account';
                if (info.hilink) panel.append(pairs.webButton(launch));
                const status = document.createElement('small');
                status.setAttribute('role', 'status');
                if (info.automatic) {
                    const off = document.createElement('button');
                    off.type = 'button';
                    off.className = 'cbi-button';
                    off.textContent = 'Отключить автовход для ' + info.account;
                    off.onclick = async () => {
                        off.disabled = true;
                        try {
                            const reply = await post('/usb-panel', {token, path: info.path, forgetLogin: true});
                            if (!reply.ok) throw new Error();
                            location.reload();
                        } catch (_) {
                            status.textContent = 'Не удалось отключить автовход.';
                            off.disabled = false;
                        }
                    };
                    panel.append(off, status);
                    if (!info.manual) {
                        status.textContent = 'Автовход включён для ' + info.account + '.';
                        return panel;
                    }
                }
                function field(text, type, value) {
                    const label = document.createElement('label');
                    label.append(document.createTextNode(text));
                    const input = document.createElement('input');
                    input.type = type;
                    input.autocomplete = type === 'password' ? 'current-password' : 'username';
                    input.className = 'cbi-input-text';
                    input.required = true;
                    input.maxLength = 512;
                    input.value = value;
                    label.append(input);
                    panel.append(label);
                    return input;
                }
                const disconnect = stick && !usb;
                const user = !disconnect && field('Логин модема', 'text', usb ? 'admin' : 'root');
                const initial = usb && info.preset === true ? user.value : '';
                let suggested = !!initial;
                const pass = !disconnect && field('Пароль модема', 'password', initial);
                if (usb) pass.required = false;
                const button = document.createElement('button');
                button.type = 'submit';
                button.className = 'cbi-button cbi-button-action';
                button.textContent = disconnect ? 'Отключить сеанс' : 'Войти';
                const hint = status;
                hint.textContent = usb ? 'Вход в панель ' + info.name + '. Пароль не сохраняется.'
                    : disconnect ? 'Панель USB-модема подключена. Выход сохранит мобильное соединение.'
                    : 'Вход в панель USB-модема на время сеанса. Пароль не сохраняется.';
                const modelLogin = initial && info.account && !info.manual;
                const manual = () => {
                    suggested = false;
                    button.textContent = 'Войти';
                };
                if (info.manual) {
                    hint.textContent = 'Для этого модема автовход отключён. Введите пароль вручную.';
                } else if (initial) {
                    if (modelLogin) button.textContent = 'Войти и включить автовход';
                    hint.textContent = modelLogin
                        ? 'Автовход с заводским паролем будет действовать для всех ' + info.account + '. Если вы меняли пароль, введите свой.'
                        : 'Подставлен заводской пароль. Если вы меняли его, введите свой. Пароль не сохраняется.';
                    const edited = () => {
                        manual();
                        hint.textContent = 'Вход в панель ' + info.name + '. Пароль не сохраняется.';
                    };
                    pass.addEventListener('input', edited, {once: true});
                    user.addEventListener('input', edited, {once: true});
                }
                panel.append(button, hint);
                panel.onsubmit = async ev => {
                    ev.preventDefault();
                    if (button.disabled) return;
                    button.disabled = true;
                    try {
                        const preset = suggested && user.value.trim() === initial && pass.value === initial;
                        const reply = await post(usb ? '/usb-panel' : disconnect ? '/detach' : '/attach',
                            disconnect ? {token} : {token, path: info.path, login: user.value.trim(), password: pass.value,
                                preset, remember: preset && !!modelLogin});
                        if (!reply.ok) {
                            hint.textContent = reply.status === 429 ? 'Подождите минуту и попробуйте ещё раз.'
                                : 'Не удалось подключиться. Проверьте доступность модема, логин и пароль.';
                            return;
                        }
                        const result = await reply.json();
                        if (usb) {
                            if (result.automatic && !result.manual) return location.reload();
                            hint.textContent = 'Вход выполнен. Данные обновятся при следующем опросе.';
                            return;
                        }
                        clear();
                        sessionStorage.setItem(storage, result.token);
                        if (stick) sessionStorage.removeItem('modem-peer');
                        else sessionStorage.setItem('modem-peer', '1');
                        location.reload();
                    } catch (_) {
                        hint.textContent = 'Не удалось связаться с модемом.';
                    } finally {
                        if (suggested) manual();
                        if (pass) pass.value = '';
                        button.disabled = false;
                    }
                };
                return panel;
            };
        }
        const env = {
            resource: '/luci-static/resources', media: '/luci-static/bootstrap', scriptname: '/cgi-bin/luci',
            requestpath: ['admin', 'modem', '5gmodem', name], documentroot: '/www', ubuspath: '/ubus',
            sessionid: token, token, pollinterval: 5, desktop: true, standalone: true,
            nodespec: {satisfied: true, readonly: false}
        };
        if (name === 'diagnostics' && !stick) env.dialer = {
            active: 'Сначала отключите соединение с модемом.',
            confirm: 'Подтвердите смену способа подключения в системном окне.',
            waiting: 'Ожидание модема…',
            direct: 'После переключения проверьте APN и метрику. Системный DNS останется без изменений.',
            manager: 'Управление модемом перейдёт к ModemManager. Настройки прямого подключения будут удалены.'
        };
        if (name === 'sendat') env.atConsole = (modem, port) => {
            const route = modem && modem.at_console;
            const qmi = /^mbim-qmi-([0-9]+)$/.exec(route);
            if (route === 'api' && port) return {
                label: '5gmodem API',
                note: 'Команда отправляется на модем через USB API. Изменение настроек может прервать связь.'
            };
            if (port) return {
                label: route === 'manager' ? 'ModemManager' : 'USB',
                note: route === 'manager' ? 'Доступ к AT-командам зависит от настроек ModemManager.' :
                    'Команды отправляются через USB выбранному модему.'
            };
            const note = !modem ? 'Модем пока не обнаружен.' :
                route === 'api-unavailable' ? 'Подключённое устройство не предоставило канал AT через USB API.' :
                qmi ? 'В режиме MBIM модем не предоставляет AT-порт. Последовательные порты есть в USB-конфигурации ' + qmi[1] + ' (QMI). Смена конфигурации прервёт соединение.' :
                route === 'mbim' ? 'В текущей конфигурации MBIM нет доступного канала AT.' :
                route === 'qmi' ? 'Для этого подключения QMI программа не нашла отдельный AT-порт.' :
                'У выбранного модема нет доступного AT-порта.';
            return {note, retry: 'Проверить ещё раз', status: 'AT недоступен'};
        };
        if (name === 'sendussd') {
            env.ussdUnavailable = 'Выбранный способ подключения модема не поддерживает USSD.';
            env.ussdUnknown = 'Не удалось проверить поддержку USSD. Обновите страницу.';
        }
        if (name === 'sms' && !stick) env.usbInbox = {
            direct: 'В режиме прямого подключения доступно чтение входящих SMS.',
            note: 'При загрузке входящих модем отмечает новые SMS прочитанными. Для отправки и удаления войдите в панель модема на вкладке «Модем».'
        };
        if (name === 'settings') env.renderWebSettings = ui => settings(ui).catch(() => {
            const error = document.createElement('p');
            error.textContent = 'Не удалось прочитать настройки.';
            return error;
        });
        window.L = new LuCI(env);
        // Keep the LuCI runtime and RPC namespace intact. Only application
        // links (including the SMS envelope) have short Web addresses.
        const luciUrl = L.url.bind(L);
        L.url = (...args) => {
            const value = luciUrl(...args);
            return pageUrl(value) || value;
        };
        L.require('request').then(request => request.addInterceptor(res => {
            if (res.status === 401) expired();
            if (stick && name === 'gps' && res.ok && res.url.includes('/cgi-bin/cgi-exec')) {
                try {
                    const state = res.json();
                    if (state.source === 'qmi') {
                        const banner = byId('internet');
                        banner.textContent = state.loc_status ? 'Пока нет координат. Приёмник продолжает поиск спутников.'
                            : state.error === 'loc' ? 'Приёмник остановил поиск. Попробуйте включить GPS снова.' : '';
                        banner.hidden = !banner.textContent;
                    }
                } catch (_) { /* plain text command output */ }
            }
        }));
        L.require(root.dataset.module).catch(error => { byId('view').textContent = String(error); });
        if (stick && name === 'stats') {
            byId('internet').classList.add('note');
            byId('internet').textContent = 'Графики и трафик за время наблюдения в этом сеансе. Данные хранятся в памяти.';
            byId('internet').hidden = false;
        }
    }
    function show(mode) {
        const modem = mode === 'device';
        byId('app').hidden = true;
        byId('gate').hidden = false;
        form.hidden = false;
        byId('prompt').textContent = modem ? 'Для доступа к USB-модему введите данные его панели управления.' : 'Введите пароль приложения.';
        byId('credentials').hidden = !modem;
        byId('enter').textContent = modem ? 'Подключить' : 'Войти';
        byId('password-label').textContent = modem ? 'Пароль модема' : 'Пароль';
        byId('password').required = true;
        form.onsubmit = ev => {
            ev.preventDefault();
            login(byId('password').value);
        };
    }
    async function login(password) {
        byId('enter').disabled = true;
        byId('error').textContent = '';
        try {
            const response = await post('/login', {
                login: byId('user').value, password, token
            });
            if (!response.ok) {
                show(device ? 'device' : 'password');
                byId('error').textContent = response.status === 429 ? 'Подождите минуту и попробуйте ещё раз.'
                    : response.status === 401 ? 'Проверьте данные для входа.' : 'Не удалось выполнить вход.';
                return;
            }
            token = (await response.json()).token;
            clear();
            sessionStorage.removeItem('modem-peer');
            sessionStorage.setItem(storage, token);
            const next = sessionStorage.getItem('modem-next');
            sessionStorage.removeItem('modem-next');
            location.replace(pageUrl(next) || home);
        } catch (_) {
            form.hidden = false;
            byId('error').textContent = 'Не удалось открыть интерфейс. Обновите страницу.';
        } finally {
            byId('password').value = '';
            byId('enter').disabled = false;
        }
    }
    if (token && root.dataset.page) {
        start();
    } else if (root.dataset.page) {
        sessionStorage.setItem('modem-next', location.pathname + location.search + location.hash);
        location.replace('/');
    } else {
        access.then(async opt => {
            if (token && (await post('/ready', {token})).ok) return location.replace(home);
            clear();
            if (opt.mode === 'open') return login('');
            show(opt.mode);
        }).catch(() => {
            form.hidden = false;
            byId('error').textContent = 'Сервер недоступен. Обновите страницу.';
        });
    }
})();
