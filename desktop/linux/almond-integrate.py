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
let native_modem_bands = null, native_modem_sms = null;
let native_modem_titles = ["Модем", "Радиометрики", "SMS", "Диапазоны"];
'''


def insert(source, marker, replacement):
    if source.count(marker) != 1:
        raise ValueError(f"Unexpected Almond LCD source near {marker!r}")
    return source.replace(marker, replacement, 1)


def patch(source):
    if "import * as NativeModem" in source:
        return patch_readability(patch_page_scope(patch_classic_rows(patch_pages(patch_tile_style(source)))))
    source = source.replace(OLD_DIRECT, "", 1)
    source = insert(source, "import * as Cards from './card-ui.uc';",
                    "import * as Cards from './card-ui.uc';\nimport * as NativeModem from './5gmodem-page.uc';")
    source = insert(source, '    // EC21: uqmi script JSON',
                    '''    let modem_widgets = NativeModem.widgets(NativeModem.state());
    if (modem_widgets) d.lte = modem_widgets;

    // EC21: uqmi script JSON''')
    source = insert(source, 'function page_sig() {',
                    '''function page_sig() {
    if (st.page == "lte") return "lte|" + clock_str() + "|" + sprintf("%J", NativeModem.state());''')
    source = insert(source, 'debian_draw_modem = function() {',
                    '''let native_operator_icons = {};
try { native_operator_icons = json(fs.readfile("/opt/almond-lcd-ui/5gmodem-operators.json")) ?? {}; }
catch (error) {}

function native_modem_area() { return {x:GX, y:GVT, w:GW, h:GVB-GVT}; }

function native_operator_logo(code, box) {
    let runs = native_operator_icons[code];
    if (!runs) return;
    let x = box.x + 16, y = box.y + 10;
    lcd_rect(x, y, 20, 20, Cards.style(card_cfg(), 1)[1]);
    for (let span in runs) lcd_rect(x + span[0], y + span[1], span[2], 1, span[3]);
}

debian_draw_modem = function() {
    let native = NativeModem.state();
    if (native.enabled != null) {
        debian_begin(tr("Modem"));
        NativeModem.draw(Cards, card_paint, card_cfg(), native_modem_area(), native, native_operator_logo);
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
            let action = NativeModem.action(Cards, native_modem_area(), tx, ty);
            if (action == "apn") debian_edit("APN модема", native.apn);
            else if (action == "metric") debian_edit("Метрика модема", "" + native.metric);
            else if (action == "toggle") NativeModem.request(action);
            return true;
        }
        if (debian_hit(tx, ty, 1)''')
    return patch_readability(patch_page_scope(patch_classic_rows(patch_pages(patch_tile_style(source)))))


def patch_tile_style(source):
    if "function native_modem_tile(" in source:
        return source
    source = insert(source, 'function native_operator_logo(code, box) {',
                    '''function native_modem_tile(box, model, item, operator) {
    if (cards_on()) {
        Cards.tile(card_paint, card_cfg(), box, model);
        return;
    }
    let accent = model.tone == 2 ? C.green : C.accent;
    let card = gcard(box.x, box.y, box.w, box.h, accent);
    let indent = item == "operator" && native_operator_icons[operator] ? 24 : 0;
    lcd_text_fit(card.ix + indent, box.y + 7, model.label, C.gray, C.widget, 1, box.w - 24 - indent);
    lcd_text_fit(card.ix, box.y + 24, model.value ?? "—", C.white, C.widget,
                 model.reading ? 2 : 1, box.w - 24);
    if (model.note) lcd_text_fit(card.ix, box.y + box.h - 13, model.note, C.gray, C.widget, 1, box.w - 24);
}

function native_operator_logo(code, box) {''')
    source = insert(source, 'let x = box.x + 16, y = box.y + 10;',
                    'let x = box.x + 16, y = box.y + (cards_on() ? 10 : 4);')
    source = insert(source, 'lcd_rect(x, y, 20, 20, Cards.style(card_cfg(), 1)[1]);',
                    'lcd_rect(x, y, 20, 20, cards_on() ? Cards.style(card_cfg(), 1)[1] : C.widget);')
    return insert(source, 'NativeModem.draw(Cards, card_paint, card_cfg(), native_modem_area(), native, native_operator_logo);',
                  'NativeModem.draw(Cards, native_modem_area(), native, native_modem_tile, native_operator_logo);')


def patch_pages(source):
    if "let native_modem_page" in source:
        return source
    source = insert(source, "import * as NativeModem from './5gmodem-page.uc';",
                    "import * as NativeModem from './5gmodem-page.uc';\n" + PAGE_STATE)
    source = insert(source, '''        debian_begin(tr("Modem"));
        NativeModem.draw(Cards, native_modem_area(), native, native_modem_tile, native_operator_logo);
        debian_finish();''', '''        debian_begin(native_modem_titles[native_modem_page]);
        if (native_modem_page == 0)
            NativeModem.draw(Cards, native_modem_area(), native, native_modem_tile, native_operator_logo);
        else
            NativeModem.extra(Cards, native_modem_area(), native, native_modem_tile,
                              native_modem_page, native_modem_offset,
                              native_modem_page == 2 ? native_modem_sms : native_modem_bands);
        draw_back_pager(native_modem_page, length(native_modem_titles), false);
        lcd_flush();''')
    source = insert(source, 'function go_page(p, is_back) {', '''function go_page(p, is_back) {
    if (p == "lte" && st.page == "menu" && !is_back) {
        native_modem_page = 0;
        native_modem_offset = 0;
        native_modem_bands = null;
        native_modem_sms = null;
    }''')
    source = insert(source, '''debian_handle_touch = function(tx, ty, motion) {
    if (motion || ty >= BACK_Y) return false;''', '''debian_handle_touch = function(tx, ty, motion) {
    if (!motion && st.page == "lte" && ty >= BACK_Y && NativeModem.state().enabled != null) {
        let hit = pager_hit(tx, ty, length(native_modem_titles));
        if (hit == PAGER_BACK) {
            if (native_modem_sms != null) { native_modem_sms = null; debian_draw_modem(); }
            else go_back();
        } else if (hit == PAGER_PREV || hit == PAGER_NEXT) {
            let count = length(native_modem_titles);
            native_modem_page = (native_modem_page + hit + count) % count;
            native_modem_offset = 0;
            native_modem_sms = null;
            native_modem_bands = null;
            if (native_modem_page == 2) NativeModem.request("sms");
            if (native_modem_page == 3) NativeModem.request("bands");
            debian_draw_modem();
        }
        return true;
    }
    if (motion || ty >= BACK_Y) return false;''')
    return insert(source, '''            let action = NativeModem.action(Cards, native_modem_area(), tx, ty);''',
                  '''            if (native_modem_page != 0) {
                let i = NativeModem.extra_hit(Cards, native_modem_area(), tx, ty);
                if (native_modem_page == 2 && native_modem_sms == null) {
                    let rows = NativeModem.sms();
                    if (i == 12) NativeModem.request("sms");
                    else if (i == 13) native_modem_offset = max(0, native_modem_offset - 3);
                    else if (i == 14 && native_modem_offset + 3 < length(rows)) native_modem_offset += 3;
                    else if (i >= 0 && i < 12 && rows[native_modem_offset + int(i / 4)])
                        native_modem_sms = native_modem_offset + int(i / 4);
                } else if (native_modem_page == 3) {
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
            let action = NativeModem.action(Cards, native_modem_area(), tx, ty);''')


def patch_page_scope(source):
    early = "import * as NativeModem from './5gmodem-page.uc';\n" + PAGE_STATE
    if early in source:
        return source
    source = insert(source, PAGE_STATE, "")
    return insert(source, "import * as NativeModem from './5gmodem-page.uc';", early)


def patch_classic_rows(source):
    if "for (let row in model.rows ?? [])" in source:
        return source
    return insert(source, '''    if (model.note) lcd_text_fit(card.ix, box.y + box.h - 13, model.note, C.gray, C.widget, 1, box.w - 24);
}''', '''    if (model.note) lcd_text_fit(card.ix, box.y + box.h - 13, model.note, C.gray, C.widget, 1, box.w - 24);
    let y = box.y + 42;
    for (let row in model.rows ?? []) {
        if (y + 10 >= box.y + box.h) break;
        lcd_text_fit(card.ix, y, row[0], C.white, C.widget, 1, box.w - 24);
        y += 14;
    }
}''')


def patch_readability(source):
    if "NativeModem.sms_revision()" in source:
        return source
    source = insert(source, '''    if (st.page == "lte") return "lte|" + clock_str() + "|" + sprintf("%J", NativeModem.state());''',
                    '''    if (st.page == "lte") return "lte|" + clock_str() + "|" + sprintf("%J", NativeModem.state())
        + (native_modem_page == 2 ? "|" + NativeModem.sms_revision() : "");''')
    return insert(source, '''    lcd_text_fit(card.ix + indent, box.y + 7, model.label, C.gray, C.widget, 1, box.w - 24 - indent);''',
                  '''    let heading = item == "status" || item == "operator";
    lcd_text_fit(card.ix + indent, box.y + 7, model.label, heading ? C.white : C.gray,
                 C.widget, heading ? 2 : 1, box.w - 24 - indent);''')


if __name__ == "__main__":
    source, output = map(Path, sys.argv[1:])
    output.write_text(patch(source.read_text()))
