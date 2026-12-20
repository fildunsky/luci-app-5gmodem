#!/usr/bin/python3
"""Wire the Debian 5gmodem page into the installed Almond LCD UI."""

from pathlib import Path
import sys


OLD_DIRECT = '''    if (!is_back && st.page == "menu" && p == "lte" && debian_state().modem?.launcher) {
        debian_request({op:"modem-launch"});
        return;
    }
'''
PAGE_STATE = '''let native_modem_page = 0, native_modem_offset = 0;
let native_modem_bands = null;
let native_modem_titles = ["Модем", "Радиометрики", "Диапазоны"];
'''
IMPORT = "import * as NativeModem from './5gmodem-page.uc';"
TILE_RENDERER = '''let native_operator_icons = {};
try {
    let icons = fs.readfile("/run/almond-lcd-ui/5gmodem-operators.json") ??
                fs.readfile("/opt/almond-lcd-ui/5gmodem-operators.json");
    native_operator_icons = json(icons) ?? {};
}
catch (error) {}

function native_modem_area() { return {x:GX, y:GVT, w:GW, h:GVB-GVT}; }

function native_modem_text(value, width, more) {
    let text = trim(replace("" + value, /[[:space:][:cntrl:]]+/g, " "));
    let used = 0, cut = 0;
    for (let i = 0; i < length(text);) {
        let next = i + 1;
        while (next < length(text) && (ord(text, next) & 0xC0) == 0x80) next++;
        let char = substr(text, i, next - i);
        let cyrillic = ord(char, 0) == 0xD0 || ord(char, 0) == 0xD1;
        // Upper bounds for the native LCD fonts at size 1.
        if (match(char, /^[0-9 .:-]$/)) used += 6;
        else if ((cyrillic || match(char, /^[A-Za-z]$/)) && index("WwЖжФфШшЩщЫыЮю", char) < 0) used += 8;
        else used += length(char) <= 3 ? 11 : 24;
        if (used + 11 <= width) cut = next;
        if (used > width) return substr(text, 0, cut) + "…";
        i = next;
    }
    return more ? substr(text, 0, cut) + "…" : text;
}

function native_modem_address(value, columns) {
    let rows = [], line = "";
    let groups = split(value, ":");
    for (let i = 0; i < length(groups); i++) {
        let part = groups[i] + (i + 1 < length(groups) ? ":" : "");
        if (line && length(line + part) > columns) {
            push(rows, line);
            line = "";
        }
        line += part;
    }
    if (line) push(rows, line);
    return rows;
}

function native_modem_gauge(box, model, color, dim) {
    let value = model.number;
    let raw = value == null ? null : model.gauge == "csq" ? value * 100 / 31 : MET[model.gauge].bar(value);
    let pct = raw == null ? 0 : clampi(int(raw), 0, 100);
    let options = { dim };
    dash_lab(box, options, model.label);
    dash_right(box, options, box.y + 6, model.unit);
    lcd_text_fit(box.x + 12, box.y + 23, value == null ? "—" : sprintf("%d", value),
                 color, "none", 3, box.w - 24);
    dash_bar(box, options, pct, color, "modem-" + (model.gauge_key ?? model.gauge));
}

function native_modem_gauge_color(metric, value) {
    if (value == null) return C.dim;
    if (metric == "csq") return value >= 20 ? C.green : value >= 10 ? C.orange : C.red;
    return LVC[MET[metric].lv(value)];
}

function native_modem_neighbor(box, model, ink, dim) {
    let columns = ["rsrp", "rsrq", "rssi"];
    let width = int(box.w / 4);
    dash_lab(box, { dim }, model.label);
    lcd_text_fit(box.x + 12, box.y + 23, model.value, ink, "none", 2, width - 18);
    for (let i = 0; i < length(columns); i++) {
        let metric = columns[i];
        let value = model.neighbor[metric];
        let section = { x: box.x + (i + 1) * width, y: box.y, w: width, h: box.h };
        native_modem_gauge(section, {label: uc(metric), gauge: metric, number: value,
            unit: metric == "rsrq" ? "дБ" : "дБм", gauge_key: "neighbor-" + model.neighbor_row + "-" + metric},
            native_modem_gauge_color(metric, value), dim);
    }
}

function native_sim_key(label, code) {
    let names = native_operator_icons.names ?? {}, codes = native_operator_icons.codes ?? {};
    let key = replace(replace(lc(label ?? ""), /é|É/g, "e"), /ü|Ü/g, "u");
    key = replace(replace(key, /[^a-z0-9]/g, ""), /(lte|[345]g)$/, "");
    code = replace(code ?? "", /[ -]/g, "");
    let region = (native_operator_icons.regional ?? {})[substr(code, 0, 3) + key];
    if (region) return region == "tbank" ? "25062" : region;
    if (names[key]) return names[key];
    if (codes[key]) return codes[key];
    if (label == "—" || label == "-" || !label || key == "unknown") return codes[code] ?? code;
    return code;
}

function native_modem_tile(box, model, item) {
    let accent = model.muted ? C.gray : model.tone == 2 ? C.green : model.tone == 3 ? C.orange : C.accent;
    if (model.gauge) accent = native_modem_gauge_color(model.gauge, model.number);
    else if (model.accent_rsrp != null) accent = native_modem_gauge_color("rsrp", model.accent_rsrp);
    let neutral_fill = model.muted ? C.widget : null;
    let card = gcard(box.x, box.y, box.w, box.h, accent, neutral_fill);
    let ink = C.white, secondary = C.gray, background = C.widget;
    if (model.neighbor) {
        native_modem_neighbor(box, model, ink, secondary);
        return;
    }
    if (model.gauge) {
        native_modem_gauge(box, model, accent, secondary);
        return;
    }
    let x = card.ix, bottom = box.y + box.h - 4, padding = 3;
    let icons = native_operator_icons.icons ?? native_operator_icons;
    let spans = model.symbol == "eth" ? icons.ethernet :
                model.sim == null ? null : icons[native_sim_key(model.label, model.sim)] ?? icons.default;
    let sim_size = native_operator_icons.size ?? 20;
    let symbol = model.symbol ? micon_dim(model.symbol) : null;
    if (symbol && (symbol[0] > 32 || symbol[1] > 32)) symbol = null;
    if (spans) x += sim_size + 8;
    else if (symbol) x += max(symbol[0], 24) + 8;
    let width = box.x + box.w - x - 8;
    let rows = [];
    let heading = item == "status" || item == "operator" || spans || symbol;
    if (model.label) push(rows, [model.label, heading ? ink : secondary, heading ? 2 : 1]);
    if (model.value != null && model.value != "") {
        if (model.wrap) {
            for (let line in native_modem_address(model.value, max(1, int(width / 8))))
                push(rows, [line, ink, 1]);
        } else {
            push(rows, [model.value, ink, model.reading ? 2 : 1]);
        }
    }
    if (model.note) push(rows, [model.note, secondary, 1]);
    if (model.value_first) rows = reverse(rows);
    let visible = [], height = 0;
    for (let row in rows) {
        let room = box.h - 8 - height;
        if (fpx(row[2]) + padding > room) row[2] = 1;
        let line_height = fpx(row[2]) + padding;
        if (line_height > room) break;
        height += line_height;
        push(visible, row);
    }
    let y = box.y + int((box.h - height) / 2);
    if (spans && length(visible)) {
        let sim_y = max(box.y + 3, min(bottom - sim_size,
                        y + int((fpx(visible[0][2]) - sim_size) / 2)));
        for (let span in spans)
            lcd_rect(card.ix + span[0], sim_y + span[1], span[2], 1, model.symbol == "eth" ? ink : span[3]);
    } else if (symbol && length(visible)) {
        let icon_y = max(box.y + 3, y + int((fpx(visible[0][2]) - symbol[1]) / 2));
        draw_micon(card.ix + int((max(symbol[0], 24) - symbol[0]) / 2), icon_y,
                   model.symbol, ink, 1);
    }
    for (let i = 0; i < length(visible); i++) {
        let [line, color, size] = visible[i];
        let more = i == length(visible) - 1 && length(visible) < length(rows);
        if (item == "signal" && i == 1) {
            let pct = model.number == null ? null : clampi(int(model.number), 0, 100);
            let active = pct ? int((pct + 19) / 20) : 0;
            let color = pct == null ? C.dim : LVC[MET.signal.lv(pct)];
            let empty = tint(color, 26, card.fill ?? C.widget);
            let row = fpx(size);
            for (let bar = 0; bar < 5; bar++) {
                let bar_height = int(row * (4 + bar * 3) / 16);
                lcd_rect(x + bar * 8, y + row - bar_height, 6, bar_height, bar < active ? color : empty);
            }
        } else if (y + fpx(size) <= bottom)
            lcd_text_fit(x, y, native_modem_text(line, width, more), color, background, size, width, neutral_fill);
        y += fpx(size) + padding;
    }
}

'''


def tile_renderer(source):
    renderer = TILE_RENDERER
    if "function text_fit2(" in source:
        renderer = insert(renderer, '''        } else if (y + fpx(size) <= bottom)
            lcd_text_fit(x, y, native_modem_text(line, width, more), color, background, size, width, neutral_fill);''',
                          '''        } else if (y + fpx(size) <= bottom) {
            if (i == 1 && size == 2 && match(line, /^[0-9]+(\\.[0-9]+){3}$/))
                text_fit2(x, y, line, color, background, width);
            else
                lcd_text_fit(x, y, native_modem_text(line, width, more), color, background, size, width, neutral_fill);
        }''')
    if "function cards_on(" not in source:
        return renderer
    return insert(renderer, '''    let card = gcard(box.x, box.y, box.w, box.h, accent, neutral_fill);
    let ink = C.white, secondary = C.gray, background = C.widget;''',
                  '''    let card, ink = C.white, secondary = C.gray, background = C.widget;
    if (cards_on() && !model.muted) {
        let tone = model.gauge || model.accent_rsrp != null
            ? (accent == C.green ? 2 : accent == C.orange || accent == C.red ? 3 : 1) : model.tone;
        let options = card_cfg(), [fill] = Cards.style(options, tone);
        lcd_arc_rect(box.x, box.y, box.w, box.h, fill, Cards.radius(options, box));
        card = gcard_pos(box.x, box.y, box.w, box.h);
        ink = Cards.foreground;
        secondary = Cards.muted;
        background = "none";
    } else {
        card = gcard(box.x, box.y, box.w, box.h, accent, neutral_fill);
    }''')


def insert(source, marker, replacement):
    if source.count(marker) != 1:
        raise ValueError(f"Unexpected Almond LCD source near {marker!r}")
    return source.replace(marker, replacement, 1)


def patch(source):
    source = patch_band_tones(patch_apn_widget(source))
    if IMPORT in source:
        source = patch_tile_layout(source)
        source = patch_page_scope(patch_pages(source))
        return patch_neighbors(wire_panel_features(patch_band_controls(patch_debian_sms(patch_priorities(source)))))
    source = source.replace(OLD_DIRECT, "", 1)
    source = insert(source, "'use strict';", "'use strict';\n\n" + IMPORT)
    source = insert(source, '    // EC21: uqmi script JSON',
                    '''    let modem_widgets = NativeModem.widgets(NativeModem.state());
    if (modem_widgets) d.lte = modem_widgets;

    // EC21: uqmi script JSON''')
    source = insert(source, 'function page_sig() {',
                    '''function page_sig() {
    if (st.page == "lte") return "lte|" + clock_str() + "|" + sprintf("%J", NativeModem.state());''')
    source = insert(source, 'debian_draw_modem = function() {',
                    tile_renderer(source) + '''debian_draw_modem = function() {
    let native = NativeModem.state();
    if (native.enabled != null) {
        debian_begin(tr("Modem"));
        NativeModem.draw(native_modem_area(), native, native_modem_tile);
        debian_finish();
        return;
    }''')
    source = insert(source, '    if (debian_field == "Имя сети") debian_ap.ssid = debian_buffer;',
                    '''    if (debian_field == "APN модема") NativeModem.request("apn", debian_buffer);
    else if (debian_field == "Метрика модема") NativeModem.request("metric", debian_buffer);
    else if (debian_field == "Имя сети") debian_ap.ssid = debian_buffer;''')
    source = insert(source, '''    if (st.page == "lte") {
        if (debian_hit(tx, ty, 1)''', '''    if (st.page == "lte") {
        let native = NativeModem.state();
        if (native.enabled != null) {
            let action = NativeModem.action(native_modem_area(), tx, ty);
            if (action == "apn") debian_edit("APN модема", native.apn);
            else if (action == "metric") debian_edit("Метрика модема", "" + native.metric);
            else if (action == "toggle") NativeModem.request(action);
            return true;
        }
        if (debian_hit(tx, ty, 1)''')
    return patch_neighbors(wire_panel_features(patch_band_controls(patch_debian_sms(patch_priorities(patch_pages(source))))))


def wire_modem_presence(source):
    # The Debian collector only knows about ModemManager. A Web USB panel
    # also supplies live modem widgets, even if the collector reported false.
    return source.replace("if (modem_widgets) d.lte = modem_widgets;",
                          "if (modem_widgets) { d.lte = modem_widgets; d.modem_present = true; }", 1)


def wire_panel_features(source):
    source = wire_modem_presence(source)
    if "let STATUS_ETH_SPANS = null;" in source:
        source = insert(source, "function native_modem_area() {",
                        "STATUS_ETH_SPANS = native_operator_icons.icons?.status_ethernet;\n\n"
                        "function native_modem_area() {")
    has_radio_card = "function draw_radio_metrics_card(" in source
    if "let platform_page_clock = null;" in source:
        page = 1 if has_radio_card else 0
        source = insert(source, "function native_modem_area() {",
                        f'platform_page_clock = () => st.page == "lte" && native_modem_page == {page}\n'
                        '    ? NativeModem.connection_seconds(NativeModem.state()) ?? "" : null;\n\n'
                        "function native_modem_area() {")
    if not has_radio_card:
        return source
    # Re-staging replaces the tile renderer but keeps the existing page calls.
    for call, extra in (("NativeModem.draw(native_modem_area(), native, native_modem_tile", "draw_radio_metrics_card"),
                        ("native_modem_page, native_modem_offset, native_modem_bands", "true")):
        updated = f"{call}, {extra});"
        original = call + ");"
        if source.count(updated) + source.count(original) != 1:
            raise ValueError(f"Unexpected Almond LCD source near {call!r}")
        source = source.replace(original, updated, 1)
    return source


def patch_band_tones(source):
    if 'function lcd_text_fit(x, y, text, color, bg, sz, fit, fade_fill)' in source:
        return source
    start = source.index('function lcd_text_fit(')
    end = source.index('\n}', start) + 2
    text_fit = insert(source[start:end], 'bg, sz, fit)', 'bg, sz, fit, fade_fill)')
    text_fit = insert(text_fit, 'let style = text_style(x, y, color, bg);',
                      'let style = text_style(x, y, color, bg);\n'
                      '    if (fade_fill != null) style[0] = tint(style[0], 50, fade_fill);')
    source = source[:start] + text_fit + source[end:]
    source = insert(source, 'function gcard(x, y, w, h, accent)',
                    'function gcard(x, y, w, h, accent, fill)')
    return insert(source, 'b.fill = color_tile_fill(null, accent);',
                  'b.fill = fill ?? color_tile_fill(null, accent);')


def patch_band_controls(source):
    if "NativeModem.band_choices(native)" in source:
        return source
    source = insert(source, 'let available = native.bands?.available ?? [];',
                    'let available = NativeModem.band_choices(native);')
    source = insert(source, 'NativeModem.request("bands.set", native_modem_bands);',
                    'NativeModem.apply_bands(native, native_modem_bands);')
    return insert(source, 'native_modem_bands ??= native.bands?.selected ?? [];',
                  'native_modem_bands ??= filter(available, b => index(native.bands?.selected ?? [], b) >= 0);')


def patch_apn_widget(source):
    return source.replace('''    if (t.k == "apn") {
        dash_simple(b, o, A_PURPLE, "APN", tcut(d?.lte?.apn ?? "--", 22),
                    tcut(sprintf("%s %s", tr("online"), conn_fmt(d?.lte?.conn_time)), 22),''',
                          '''    if (t.k == "apn") {
        let connected = conn_fmt(d?.lte?.conn_time);
        dash_simple(b, o, A_PURPLE, "APN", tcut(d?.lte?.apn ?? "--", 22),
                    connected ? tcut(sprintf("%s %s", tr("online"), connected), 22) : "",''', 1)


def patch_pages(source):
    if "let native_modem_page" in source:
        return source
    source = insert(source, IMPORT, IMPORT + "\n" + PAGE_STATE)
    source = insert(source, '''        debian_begin(tr("Modem"));
        NativeModem.draw(native_modem_area(), native, native_modem_tile);
        debian_finish();''', '''        debian_begin(native_modem_titles[native_modem_page]);
        if (native_modem_page == 0)
            NativeModem.draw(native_modem_area(), native, native_modem_tile);
        else
            NativeModem.extra(native_modem_area(), native, native_modem_tile,
                              native_modem_page, native_modem_offset, native_modem_bands);
        draw_back_pager(native_modem_page, length(native_modem_titles), false);
        lcd_flush();''')
    source = insert(source, 'function go_page(p, is_back) {', '''function go_page(p, is_back) {
    if (p == "lte" && st.page == "menu" && !is_back) {
        native_modem_page = 0;
        native_modem_offset = 0;
        native_modem_bands = null;
    }''')
    source = insert(source, '''debian_handle_touch = function(tx, ty, motion) {
    if (motion || ty >= BACK_Y) return false;''', '''debian_handle_touch = function(tx, ty, motion) {
    if (!motion && st.page == "lte" && ty >= BACK_Y && NativeModem.state().enabled != null) {
        let hit = pager_hit(tx, ty, length(native_modem_titles));
        if (hit == PAGER_BACK) go_back();
        else if (hit == PAGER_PREV || hit == PAGER_NEXT) {
            let count = length(native_modem_titles);
            native_modem_page = (native_modem_page + hit + count) % count;
            native_modem_offset = 0;
            native_modem_bands = null;
            if (native_modem_page == 2) NativeModem.request("bands");
            debian_draw_modem();
        }
        return true;
    }
    if (motion || ty >= BACK_Y) return false;''')
    return insert(source, '''            let action = NativeModem.action(native_modem_area(), tx, ty);''',
                  '''            if (native_modem_page != 0) {
                let i = NativeModem.extra_hit(native_modem_area(), tx, ty);
                if (native_modem_page == 2) {
                    let available = native.bands?.available ?? [];
                    if (i == 12) native_modem_offset = max(0, native_modem_offset - 12);
                    else if (i == 13 && native_modem_offset + 12 < length(available)) native_modem_offset += 12;
                    else if (i == 14) native_modem_bands = available;
                    else if (i == 15 && length(native_modem_bands ?? []))
                        NativeModem.request("bands.set", native_modem_bands);
                    else if (i >= 0 && i < 12 && available[native_modem_offset + i]) {
                        let band = available[native_modem_offset + i];
                        native_modem_bands ??= native.bands?.selected ?? [];
                        if (index(native_modem_bands, band) >= 0)
                            native_modem_bands = filter(native_modem_bands, (b) => b != band);
                        else push(native_modem_bands, band);
                    }
                }
                debian_draw_modem();
                return true;
            }
            let action = NativeModem.action(native_modem_area(), tx, ty);''')


def patch_page_scope(source):
    early = IMPORT + "\n" + PAGE_STATE
    if IMPORT + "\nlet native_modem_page" in source:
        return source
    source = insert(source, PAGE_STATE, "")
    return insert(source, IMPORT, early)


def patch_priorities(source):
    if "NativeModem.priority_hit(" in source:
        return source
    source = insert(source, '''"Модем", "Радиометрики", "Диапазоны"];''',
                    '''"Модем", "Радиометрики", "Диапазоны", "Приоритеты интернета"];''')
    source = insert(source, '''        else
            NativeModem.extra(native_modem_area(), native, native_modem_tile,''',
                    '''        else if (native_modem_page == 3)
            NativeModem.priorities(native_modem_area(), native, native_modem_tile, native_modem_offset);
        else
            NativeModem.extra(native_modem_area(), native, native_modem_tile,''')
    source = insert(source, '''            if (native_modem_page != 0) {''',
                    '''            if (native_modem_page == 3) {
                let action = NativeModem.priority_hit(native_modem_area(), native, tx, ty, native_modem_offset);
                if (type(action) == "int") {
                    native_modem_offset += action;
                    debian_draw_modem();
                } else if (type(action) == "string") {
                    NativeModem.request("priority", action);
                    st.toast = {msg:"Меняю приоритет…", color:C.cyan, bg:C.widget, until:time()+3};
                    lcd_flush();
                }
                return true;
            }
            if (native_modem_page != 0) {''')
    return insert(source, '''            else if (action == "metric") debian_edit("Метрика модема", "" + native.metric);''',
                  '''            else if (action == "priorities") {
                    native_modem_page = 3;
                native_modem_offset = 0;
                debian_draw_modem();
            }''')


def patch_neighbors(source):
    if "NativeModem.neighbor_pages(" in source:
        return source
    source = insert(source, '        debian_begin(native_modem_titles[native_modem_page]);',
                    '''        let fixed_pages = length(native_modem_titles);
        let neighbor_pages = NativeModem.neighbor_pages(native);
        let count = fixed_pages + neighbor_pages;
        native_modem_page = min(native_modem_page, count - 1);
        let title = native_modem_titles[native_modem_page] ?? "Соседние соты";
        if (native_modem_page >= fixed_pages && neighbor_pages > 1)
            title += sprintf(" %d/%d", native_modem_page - fixed_pages + 1, neighbor_pages);
        debian_begin(title);''')
    source = insert(source, 'draw_back_pager(native_modem_page, length(native_modem_titles), false);',
                    'draw_back_pager(native_modem_page, count, false);')
    return insert(source, '''        let hit = pager_hit(tx, ty, length(native_modem_titles));
        if (hit == PAGER_BACK) go_back();
        else if (hit == PAGER_PREV || hit == PAGER_NEXT) {
            let count = length(native_modem_titles);
            native_modem_page = (native_modem_page + hit + count) % count;''',
                  '''        let count = length(native_modem_titles) + NativeModem.neighbor_pages(NativeModem.state());
        let hit = pager_hit(tx, ty, count);
        if (hit == PAGER_BACK) go_back();
        else if (hit == PAGER_PREV || hit == PAGER_NEXT) {
            native_modem_page = (min(native_modem_page, count - 1) + hit + count) % count;''')


def patch_tile_layout(source):
    start = source.index("let native_operator_icons = {};")
    end = source.index("debian_draw_modem = function() {", start)
    source = source[:start] + tile_renderer(source) + source[end:]
    source = source.replace("NativeModem.draw(Cards, card_paint, card_cfg(), ",
                            "NativeModem.draw(")
    for grid in ("Cards", "NativeModemGrid"):
        for name in ("draw", "extra", "action", "extra_hit"):
            source = source.replace(f"NativeModem.{name}({grid}, ", f"NativeModem.{name}(")
    source = source.replace(", native_modem_tile, native_operator_logo)", ", native_modem_tile)")
    if "native_operator_logo" in source:
        raise ValueError("Unexpected call to the old modem logo renderer")
    return source


def patch_debian_sms(source):
    source = remove_legacy_sms_pager(source)
    if "NativeModem.sms_snapshot()" not in source:
        source = wire_native_sms(source)
    if 'st.sms_refresh_token = NativeModem.sms_request("refresh");' in source:
        return source
    source = insert(source, '''        return base + sprintf("|%d|%d|%d|%d", st.sms_pg, st.sms_i,
                              cs ? cs.mtime : 0, st.sms_nobridge ? 1 : 0);''',
                    '''        return base + sprintf("|%d|%d|%d|%d|%d", st.sms_pg, st.sms_i,
                              cs ? cs.inode : 0, cs ? cs.mtime : 0,
                              st.sms_wait && time() - st.sms_wait_since >= 15 ? 1 : 0);''')
    return replace_sms_hooks(source)


def wire_native_sms(source):
    source = insert(source, 'let SMS_CACHE = "/run/almond-lcd-ui/lcd_sms.json";',
                    'let SMS_CACHE = "/run/5gmodem-lcd/sms.json";')
    source = insert(source, '    if (!st.blank) {\n        let mem =',
                    '''    d.sms_new = length(NativeModem.sms_snapshot()?.unread ?? []);
    if (!st.blank) {
        let mem =''')
    source = insert(source, '''            else if (action == "priorities") {''',
                    '''            else if (action == "sms") {
                st.sms_pg = 0;
                st.sms_i = -1;
                sms_refresh();
                go_page("sms");
            }
            else if (action == "priorities") {''')
    start = source.index('    if (st.page == "sms") {\n        let list = sms_list();')
    end = source.index('    if (st.page == "menu") {', start)
    touch = source[start:end].replace('back_press_fx(); go_page("menu");',
                                      'back_press_fx(); go_back();')
    touch = touch.replace('back_press_fx(); go_page("sms");',
                          'back_press_fx(); go_back();')
    return source[:start] + touch + source[end:]


def replace_sms_hooks(source):
    for name, body in {
        'sms_unread': '''    let unread = {};
    for (let key in NativeModem.sms_snapshot()?.unread ?? []) unread[key] = true;
    return unread;''',
        'sms_mark_read': '''    st.sms_open_id = m?.id;
    NativeModem.sms_request("seen", m);''',
        'sms_refresh': '''    st.sms_nobridge = false;
    st.sms_wait = true;
    st.sms_wait_since = time();
    st.sms_refresh_token = NativeModem.sms_request("refresh");''',
        'sms_delete': '''    NativeModem.sms_request("delete", m);''',
        'sms_list': '''    let stamp = fs.stat(SMS_CACHE);
    if (!stamp) return null;
    let revision = sprintf("%d/%d", stamp.inode, stamp.mtime);
    if (st.sms == null || st.sms_wait || st.sms_ts != revision) {
        let snapshot = NativeModem.sms_snapshot();
        if (st.sms_wait && (!st.sms_refresh_token || snapshot?.refresh != st.sms_refresh_token))
            return null;
        if (type(snapshot?.messages) != "array") return null;
        st.sms = snapshot.messages;
        st.sms_ts = revision;
        st.sms_wait = false;
        if (st.page == "sms1" && st.sms_open_id != null)
            st.sms_i = index(map(st.sms, m => m.id), st.sms_open_id);
        if (snapshot.error)
            st.toast = {msg:snapshot.error, color:C.orange, bg:C.widget, until:time()+4};
    }
    return st.sms;''',
    }.items():
        start = source.index(f"function {name}(")
        opening = source.index("{", start)
        end = source.index("\n}", opening) + 2
        source = source[:opening + 1] + "\n" + body + "\n}" + source[end:]
    return source


def remove_legacy_sms_pager(source):
    if "native_modem_sms" not in source:
        return source
    source = insert(source, 'let native_modem_bands = null, native_modem_sms = null;',
                    'let native_modem_bands = null;')
    source = insert(source, '"Радиометрики", "SMS", "Диапазоны"', '"Радиометрики", "Диапазоны"')
    source = insert(source, '''sprintf("%J", NativeModem.state())
        + (native_modem_page == 2 ? "|" + NativeModem.sms_revision() : "");''',
                    '''sprintf("%J", NativeModem.state());''')
    source = insert(source, '''                              native_modem_page, native_modem_offset,
                              native_modem_page == 2 ? native_modem_sms : native_modem_bands);''',
                    '''                              native_modem_page, native_modem_offset, native_modem_bands);''')
    source = insert(source, '''        if (hit == PAGER_BACK) {
            if (native_modem_sms != null) { native_modem_sms = null; debian_draw_modem(); }
            else go_back();
        } else if (hit == PAGER_PREV || hit == PAGER_NEXT) {''',
                    '''        if (hit == PAGER_BACK) go_back();
        else if (hit == PAGER_PREV || hit == PAGER_NEXT) {''')
    source = source.replace('            native_modem_sms = null;\n', '')
    source = source.replace('        native_modem_sms = null;\n', '')
    source = insert(source, '            if (native_modem_page == 2) NativeModem.request("sms");\n', '')
    start = source.index('                if (native_modem_page == 2 && native_modem_sms == null) {')
    end = source.index('                    let available = native.bands?.available ?? [];', start)
    source = source[:start] + '                if (native_modem_page == 2) {\n' + source[end:]
    source = insert(source, 'if (native_modem_page == 3) NativeModem.request("bands");',
                    'if (native_modem_page == 2) NativeModem.request("bands");')
    source = source.replace('native_modem_page == 4', 'native_modem_page == 3')
    return insert(source, 'native_modem_page = 4;', 'native_modem_page = 3;')


if __name__ == "__main__":
    source, output = map(Path, sys.argv[1:])
    output.write_text(patch(source.read_text()))
