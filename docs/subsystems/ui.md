# UI: LuCI views and shared JS helpers

The web UI lives in `htdocs/luci-static/resources/view/modem5g/`. `5gdetail.js` is the "Network" page (modem card, cell info, CA/neighbour/antenna tables, band management, TTL, simple view). `modemtabs.js` is the modem switcher bar shown on every page, and it also decides which menu tabs are visible. `mutil.js` holds stateless helpers shared by all pages: band frequency tables, labels, formatters, the signal quality scale, operator icons and localStorage hygiene. `align.js` is the antenna alignment page, `5gstats.js` the statistics page, `buttons.js` the hardware buttons page, `sms.js` the SMS page (conversations, feed and composer; `readsms.js` and `sendsms.js` only redirect to it), and `gps.js` the GPS page. Shared styling is in `modem.css`, described in [ui-css.md](ui-css.md); each redesigned page adds its own `page-<name>.css` (sms, ussd, at, modem, align, stats, buttons, esim, settings), loaded once by its view. Polling and snapshot freshness on the backend side are covered in [polling.md](polling.md).

## Interface layouts

LuCI and desktop Web use `modemtabs.js` and `page-design.css` for the New and Classic layouts. Classic is the default when the browser has no saved choice in `5gmodem.design.v1`. Switching uses the `tg-modern` class and keeps the original modem tabs, page controls, unsaved forms and poll handlers mounted. See the [widget design guide](widget-design.md) for sizing, states and the layout checklist.

The header groups the layout selector, Pro switch and privacy button on every page. Network adds freshness and arrangement controls to that row. Pro starts on. Turning it off simplifies the modem summary and hides the detailed Network panels. Classic uses its original Network card with Pro on or off. Only New moves the unread SMS link beside the operator and adds the background logo. LuCI keeps the existing `simple_view` option (1 means Pro is off) and uses the Settings form queue when available. Standalone Web stores the same value per browser in `5gmodem.simple.v1` so it also works with read-only devices. Customize edits the current mode without changing this preference.

On Network, `netpri.js` supplies the priority, ping, speed test and service widgets. It owns polling, link selection and actions in both layouts. Classic retains the original row and block arranger. New uses the same widget editor in both simple and Pro mode.

In the New layout, each ping destination and service has its own card. Desktop uses four equal columns, subdivided for eighth-width cards. By default Internet priorities and compact checks appear above the full-width modem summary. On small screens priorities use a full row. Saved layouts keep their chosen widths. Customize lets users move, resize and hide individual cards. Editing disables live actions until Save or Cancel. OpenWrt and Web share the same layout format. Each host saves one layout per mode through `setopt.sh widgets`. The first import expands legacy browser groups into individual cards. Subsequent saves check the layout revision to protect edits from other browsers. Wide widgets reuse samples from the current speed test and up to 30 successful pings per host on the active uplink. No extra probes run for the charts.

In New, the shared modem summary on other pages reads the selected modem’s cached snapshot with `peek`. It drops data for another path or a sample at least 30 seconds old. Network and the read-only pages share the same fixed summary grid and connection renderer. The blurred operator mark uses the local SIM icon catalog and clears on SIM removal. The card shows the phone number and connection details when available. Rate indicators start at zero until two counter samples are available. Radio metrics stay in their Network widgets. These views use classes instead of the live form IDs. The SMS list has an unread filter for both conversations and individual messages. Changing the filter clears the selection. With this filter active, bulk actions from the list only include unread messages.

The Network summary keeps one unread SMS link. Classic keeps it next to the SIM controls. Switching the selected modem clears the count before the next refresh. Network mode applies to the whole modem and stays above the band tabs. Each tab shows its band grid and related controls. LTE includes aggregation and LTE cell lock. The NSA and SA tabs share the 5G mode and NR lock controls. All shows every supported group with its label. A modem can offer a control without a writable band list. Switching tabs preserves pending edits, and Apply still covers all edited groups.

On Network, `mobileview.js` passes the existing selected modem snapshot to `dashboard.js`. On the first fresh signal sample, the cards and the History block share a single background history read, even when the block is collapsed. RSRP, RSRQ, SINR and RSSI sparklines use the current carrier’s samples and preserve their relative timing. In the new layout, the previews group closely spaced readings, using the mean for signal and temperature and the peak rate for traffic. The curve follows the same midpoint rule as Statistics and ends at the latest sample. The pinned chart keeps all samples. Metrics outside the history ring use up to 60 live readings. A manually pinned chart still responds to metric clicks. The default cards have no popup. Internet priorities keep the configured card backgrounds. The New layout keeps widgets open and uses Customize to change their order. The network generation filter keeps all existing band controls mounted, including edits in other groups. Selection, validation and writes still belong to the original handlers. Saved metric and antenna widgets support eighth, quarter, half and full widths. On wide screens the default layout places antennas on the left and the available TTL and restart controls on the right. Quarter-width antennas retain the vertical scales. Eighth-width antennas use a numeric RX list with any additional per-chain readings. Wider previews retain more samples. Eighth-width cards omit graphs, wrap to two per row on phones and use the same grid in the editor. Open Customize to resize, move or remove a compact widget. A missed receive-chain reading keeps the last successful set and displays its local time for the same modem, SIM, cell and carrier. The table and pinned widget share this in-memory data. Saved layouts omit radio samples and device identifiers.

Both layouts merge the last ten minutes of PCC and SCC samples with the open tab’s readings. OpenWrt records completed snapshots in tmpfs. The Linux Web service keeps a bounded in-memory history per modem and SIM. A paired session can read the remote history for its current modem. Older peers fall back to available local samples. A cache read never triggers another radio poll. When a populated Receive chains widget is pinned, it replaces the separate antenna table and includes any available per-chain RSRQ and RSSI. The selector appears when secondary carriers provide readings. Each SCC slot has a separate series per modem and starts over if its band, channel, PCI or LTE anchor changes. A lost selection falls back to PCC.

In the New modem card the phone number or location stays under the operator. Carrier badges omit frequencies. Each badge wraps with its plus sign, and two consecutive NR carriers on the same band wrap together. The distance appears beside the on-air bandwidth. Hover or tap the address to see IPv6. On Network the SIM buttons sit above the APN in the wide layout and under the number on phones. Only Classic moves them into a separate mobile panel.

The New layout uses shared header and form styles across the secondary pages. The AT and USSD template filters act on the currently loaded rows. They never fill the command input or submit a request. Switching to Classic clears the filter and restores the original AT group state. The design stylesheet uses LuCI’s resource version to avoid mixing old CSS and new page scripts after updates.

## Shared CSS and theme probes

- `modemtabs.js` injects `modem.css` once (`#tg-modem-css`). Every app page requires `modemtabs`, so one loader is enough, and the file is cached like any other static asset. Before this, 19 `<style>` blocks were rebuilt on every page load.
- `buttons.js` shows no modem bar but still requires `modemtabs` and calls `refreshMenuTabs()` in `load`. Tabs hidden by settings ("Internet priorities only", alignment, statistics) and by the remembered eSIM/USSD state are hidden by style rules from `modemtabs`. Until 3.9.43 the page kept its own copy of the CSS loader instead, and opening Buttons showed every hidden tab again. `refreshMenuTabs` only reads uci and localStorage; it does not call the modem.
- `5gdebug.js`, `align.js` and `5gstats.js` each inject one page stylesheet (`#tg-page-modem-css`, `#tg-page-align-css`, `#tg-page-stats-css`) the same way. Their classes use the page prefix (`tg-modem-`, `tg-align-`, `tg-stats-`), so they do not depend on generic classes other pages may add to `modem.css`; tiles, bars and the collapse animation (`tg-hist-card`, `tg-mbar`, `tg-collapse`) come from `modem.css`. `align.js` used to build an inline `<style>` on every render; that CSS now lives in `page-align.css`.
- Page layout of these three views follows the Network/GPS pages: a header card in the `tginfo-general` layout (monospace title, badges, icon with a short caption, main line, status pill on the right; on phones the pill moves into the title), `tg-hist-card` tiles, and collapsible blocks with the `5gm-blk-<key>` storage keys of `collapsibleSection()` plus a summary on the right (keys `mprof`, `mdiag`, `alsnd`, `alhow`, `stset`).
- The loader IIFE has to come **after** all `'require ...'` directives. Any code between them stops LuCI from parsing the rest of the directives.
- `tg-boxed-sec` on `<html>` means the theme draws `.cbi-section` as a card (border, background or shadow). This is true for proton2025 and argon. Only these themes get an inner section padding. bootstrap does not frame sections, so the same padding showed up as empty side margins. The probe uses a real element in the page container, because a theme rule can be scoped to it. It runs once, before rendering.
- `tg-theme-argon` is set from the theme stylesheet URL. It scopes the few argon-only fixes (see ui-css.md).
- `detectBoxedHeading` (5gdetail.js) checks with a real element whether the theme renders `h3` as a card header with its own side padding (argon). It also runs once before render, so nothing jumps afterwards.
- `align.js: probeCheckmark` sets `tg-fixcheck` only when the browser shows that a checked checkbox `::after` has a mask and content but a transparent fill. See [ui-css.md#broken-checkbox-mask](ui-css.md#broken-checkbox-mask).

## Browser cache and API versioning

`modemtabs.js` and `mutil.js` export `API: 30600`. Each page's `load()` calls `fresh.check(30600, [modules...])`. If a required module reports a different API, the browser is serving stale cached JS. `fresh.js` then re-fetches every app resource found in `performance.getEntriesByType('resource')` with `cache: 'reload'` and reloads the page. A sessionStorage key limits this to once per minute. After that, it only shows a "clear the browser cache" notice. Bump `API` and every `fresh.check` value together whenever a shared module's interface changes.

## mutil.js

- `BAND_MHZ_4G` / `BAND_MHZ_5G` copy `band4g` / `band5g` from `5gmodem.sh` (Wikipedia band tables). They add a frequency even when a backend path did not supply one.
- `BAND_DL_ONLY_4G/5G`: downlink-only bands that can only work as secondary carriers. LTE 29/32/67/69/75/76 are SDL and 46 is LAA. NR n29/n75/n76 are SDL and n46 is NR-U. T99W175/MV31-W list B46 as "DL only" in the datasheet. If only such a band stays enabled, the modem has no network. `bandTitle` puts this warning in the **tooltip** and keeps the button label short (`B46`), because long labels make the band rows overflow on narrow screens.
- `netModeRank` must also match Cyrillic labels ("Авто"). The backend sends mode labels already translated. Matching only `/auto/` ranked Auto as unknown (999), so HiLink modems showed `2G, 3G, 4G, Авто`. Order: Auto, then by generation, with each combo right after its lower generation (`Auto | 2G | 2G+3G | 3G | 3G+4G | 4G | 4G+5G | 5G`, rank = `min_gen*10 + (max_gen-min_gen)`).
- `operatorIcon` matches on word boundaries. "RT-Mobile" contains "t-mobile" and "РТ-Мобайл" contains "т-мобайл", and both used to map to T-Bank. Rostelecom can only be identified by the SIM-reported name. It is in neither `providers.tsv` nor `mccmnc.dat`, and it runs on the Tele2 network, so the PLMN does not tell it apart. Regional operators and MVNOs (Motiv, Tattelecom/Letai, Vainah Telecom, SberMobile) are also matched by name. DobroSim runs on the Beeline PLMN 250-99 and shares its APN, so only the network name "DobroSim" tells it apart; it is checked before Beeline. KT (MCC 450) arrives as the short token `KT` and is matched as a standalone token.
- China Telecom, China Mobile, China Unicom and China Broadnet (CBN) icons match English names, simplified/traditional Chinese names and CMCC/CUCC/CTCC/CBN aliases. `operatorTabIcon` delegates to `mutil.operatorIcon`, so modem cards, statistics and tabs share one mapping. The SIM frames contain the original filled emblem paths and colors, uniformly scaled without redrawing. China Unicom uses the emblem from [CNCF landscape](https://github.com/cncf/landscape/blob/c72279cf19a2703779eb73b52aa90809b6a43885/hosted_logos/china-unicom.svg); China Mobile uses [KubeEdge's supporter artwork](https://github.com/kubeedge/website/blob/54b39b48222aa6d66b3aa27c04dfad556f3386e0/static/img/supporters/china-mobile.svg). China Telecom and CBN use the filled emblems mirrored in [project-cpe's provider assets](https://github.com/1orz/project-cpe/tree/9402522cfabe7f4e08c72a1f7ce556a6137190c0/frontend/public/provider). The original path data and fill colors are retained; only the viewBox and uniform placement isolate the emblem from any wordmark. Source URLs are embedded in SVG metadata and the generated offline icon bundle. The marks remain their respective owners' trademarks. The earlier Arcticons line approximations were rejected and removed. All four were visually checked at 24/32 px as well as enlarged.
- Indonesia: Telkomsel (including TSEL/Simpati/Halo aliases), IM3/Indosat, Tri/3, XL, AXIS and Smartfren. XL/AXIS/Smartfren retain distinct service brands under [XLSMART](https://www.xlsmart.co.id/en/about-xlsmart); a bare XLSMART network name uses XL artwork. South Korea: SK Telecom/SKT and LG U+/LGT, alongside the existing KT/olleh icon, with Korean name aliases. Vietnam: Viettel, VinaPhone/VNP and MobiFone/VMS. Short ambiguous names use whole-token matching: `Axis Bank`, `Three UK` and `XL Energy` must not match the Indonesian service names. The regression fixture checks both cards and tabs and confirms every returned asset exists.
- Regional artwork provenance: [IM3](https://im3-img.indosatooredoo.com/indosatassets/images/logo_Personal_IM3.svg), [AXIS](https://www.axis.co.id/img/common/logo.svg) and [MobiFone](https://www.mobifone.vn/assets/source/icon_mobile/logo.svg) supply official SVGs; [SK Telecom](https://github.com/cncf/landscape/blob/c72279cf19a2703779eb73b52aa90809b6a43885/hosted_logos/sk-telecom.svg) and [Viettel](https://github.com/cncf/landscape/blob/c72279cf19a2703779eb73b52aa90809b6a43885/hosted_logos/viettel.svg) use CNCF's mirrored brand vectors. [VinaPhone](https://github.com/tvl2503/khosim/blob/761ccf4aa74ada2cdf460198b9976846ab795e3e/src/assets/svg/vinaphone.svg) uses the filled emblem paths from the linked vector. Tri, Smartfren and LG U+ use Logo.wine vectors, with individual source URLs in each SVG's metadata. Telkomsel's [official app mark](https://assets.telkomsel.com/public/telkomsel-rejuve-logo.png) and XL's [official transparent emblem](https://static.ext.dp.xl.co.id/corpweb/pub-xlaxiata/2019-03/xl-logo.png) are embedded losslessly as PNG data inside the SVG frames. All artwork is bundled locally; rendering never fetches third-party assets. Original geometry and colors are retained, and all twelve regional marks (including KT) were visually checked at 24/32 px and enlarged.
- `localizeBytes` also translates a bare `B` (bytes). Otherwise strings like `322.0 B  2.2 КиБ` appeared. It only translates units of an already formatted string. Pass a raw number to `5gstats.js`'s own formatter instead.
- `lsSweep(prefixes, maxAgeDays)`: warm caches in localStorage (`bands5g2-<path>`, per-modem eSIM/USSD tab memory, ping state) are keyed by modem or host and never deleted. An index (`5gmodem.lsidx`) records the last access time. Unknown keys start counting from now, and keys idle past the limit (30 days by default) are removed. If the clock jumps backwards, counting simply restarts. `5gdetail.js: load` runs it.
- Signal quality scale (`QUAL_T`, `qualLevel`, `qualPct`, `QUAL_COLOR`, `QUAL_GRAD`): **one** scale for the big bars and for every table (CA, neighbours, antenna ports, alignment). `edges = [worst, t1, t2, t3, best]`, four levels Weak/Fair/Good/Excellent, each one quarter of the bar. A larger value is always better. Fill length, colour and label all come from the same edges. History: each bar used to have its own width formula (RSRQ used `115-vn`, which gives 134% at -19 dB) and its own colour thresholds. Tables used a different 3-level scale, so RSSI -66 dBm was green in the header and yellow in the CA row (2026-09-18).

## Modem tab labels

`modemtabs.js: vendor/modelFor/label`:
- The brand comes from the VID or a product string. USB descriptors often only name a platform ("VOS_5G", "Android").
- `05c6` is deliberately **not** in the VID map. It is the Qualcomm VID shared by Compal RXM-G1, Foxconn T99W175, Dell DW5930e and Thales MV31-W. Mapping it blindly to Compal named a T99W175 "Compal Generic Mobile Broadband Adapter". Real Compal units are recognised by the product string (`VOS_5G`/`RXMG1`) or by `m.model`, which profile `05c690d6` sets to "Compal RXM-G1".
- `0e8d` is Fibocom only for `0e8d:712x`.
- An exact model by VID:PID covers useless descriptors. Quectel EC21 reports "Android". The same list is kept in `netpri.sh: model_for`.
- The model parsed from `AT+CGMM` (`5gmodem.m_<path>.model`) wins over both. SimCom reports "SimTech, Incorporated", and `1e0e:9001` is shared by SIM7100/7600/8200.
- A user alias (resolved by `listmodems`: bound to IMEI, falling back to the path section) beats any automatic name. Aliases are never de-duplicated.
- When two automatic labels are identical, the USB path is appended to them. The path is tied to the physical port, so it stays the same across reboots.
- The Modem tab offers MBIM+MM only when the active modem's cdc-wdm is on `cdc_mbim` (`modemswitch.sh wdmdrv`, result `res[7]` of `_load5g`). From 3.5.21 to 3.9.6 the call was missing and the check read the LED list, so the option was hidden for everyone not already on it.
- The USB icon is shown for VID `12d1` (Huawei sticks). Having a netdev is not a usable sign, because M.2 ECM modules (FM350) have one too. An operator logo replaces the hardware icon once `listmodems` reports a recognised operator.
- Labels are cached in localStorage, so the placeholder row drawn before any request matches the final text.

## Modem switcher behaviour

- `renderBar` always draws the bar, even for one modem. It starts with a placeholder button so the row height is reserved from the first frame. Earlier, the bar appeared after two shell calls and pushed the whole page down. `attach()` inserts it above the sub-tab menu, or at the top of the content, unless the theme (proton2025) already placed a `.modembar`.
- The highlighted tab comes from sessionStorage `5gm-tab` (written on click before reload), and only if that path is still in the modem list. Waiting for `active_modem` caused a "sticks the first time" delay of up to 4 s.
- **Page identity is the clicked tab.** The path goes to sessionStorage before switch/reload. Deriving the path from `active` made two tabs show the same modem (2026-07-31).
- `modemswitch.sh switch` output is parsed. It can print `{"error":"not a modem"}` with exit 0, `{"error":"no path"}` with exit 1, or rpcd may not answer, in which case resolveDefault gives `{}`. On failure the highlight and sessionStorage go back to the previous modem, the bar clicks are re-enabled, and the page does **not** reload. A reload would show the old active modem under the new tab.
- In-place switch: if the page registered `window.__5gmInPlaceSwitch` **and** `#modemname` exists, only the card is redrawn. The handler is global and survives navigation, so the DOM check stops a dead handler from firing on SMS/USSD/settings pages. The card is redrawn immediately: data is addressed with `for=<path>`, and the warm snapshot does not depend on `active`. Switch runs in the background, through resolveDefault.
- A 12 s safety reload restores the bar if switch hangs (busy rpcd, slow hotplug resolve). Without it, the panel stayed dead with the highlight on the new tab.
- The page content fades out only at the moment reload is called. Fading on click left the page blank for up to 12 s. A timer removes the class if the reload never happens (bfcache, cancelled navigation).
- Change detection without spawning scripts: `listmodems.sh` keeps JSON in `/tmp/5gmodem/listmodems.cache`. The hotplug hook `71-5gmodem-resolve` clears it on add/remove and rebuilds it 5 s later. The bar only reads this file. The signature includes vid:pid, model and operator, because a modem swapped into the same port has the same path. An empty read is the hotplug gap, not "no modems", so the bar waits for the next tick. While the rename editor is open, the bar does not redraw.
- Rename: `modemswitch.sh setalias` (it also stamps the IMEI), then the page reloads, because the name is used in several separately built places. Only one editor can be open per row. Cancel happens on outside mousedown (capture phase, so it closes before the click switches modems) or on Escape. There is no cancel button.

## Menu tab visibility (eSIM, USSD, Alignment, Statistics)

The LuCI menu tree is cached in `/tmp/luci-indexcache.<hash>.json`. The hash is computed from the menu **files** (inode/mtime/size), not from uci values. `depends.uci` therefore keeps its old verdict while the cache lives: on 2026-08-25, `align_enabled=1` still had `"satisfied": false`. The menu nodes are now unconditional, and links are hidden with a `<style>` rule. The rule applies before paint, so the tab does not flash.

- eSIM: shown when `esim.sh status` reports `available` (an eUICC exists), not when an eSIM profile is active. `PENDING` (background probe still running) means retry a few seconds later, up to a small cap. Running 8 retries cost up to 9 `esim.sh` runs per page. State is remembered per **active modem**. If uci is not loaded yet the modem is unknown, and the tab stays hidden instead of inheriting another modem's memory. Otherwise, after switching to a Huawei (no eUICC), the tab stayed visible for the whole probe. Use `fs.exec` (ubus `file.exec`), not `fs.exec_direct`: `/cgi-bin/cgi-exec` answered "404 Executable not found" here.
- USSD: hidden only on an explicit "unsupported" verdict from `modemswitch.sh ussdsupport` (the `quirks.sh` table by vid:pid). FM350-GL answers `+CUSD` with OK and never returns a result, in any mode or encoding. Visible by default, because hiding a working tab costs more than briefly showing a dead one.
- Alignment is hidden when `align_enabled` is empty. Statistics is shown when its flag is empty, because collection is on by default. The settings page calls the refresh hook after saving, so no reload is needed.
- Tab visibility is computed after the first render. Calls made in the same tick share one ubus batch, and the page would otherwise wait for the slowest script.

## Render first

A page shows its whole layout at once and fills it in: `load()` waits only for what the layout
itself is built from (uci, cached files, the API check), and anything that asks the router to do
work (AT, scans, package manager, settings forms with port lists) runs after `render()`. Values
not known yet are dashes or `.tg-skel` placeholder bars (`modem.css`, a shimmer that stops under
`prefers-reduced-motion`). On a busy router every CGI call can take seconds, and a `load()` that
waited for them kept the page on LuCI's "Loading view…" for 15-20 s.

- SMS: the read marks and the phone book load after render; the list shows placeholder rows until
  the first `status`/`recv` and waits for the read marks so new messages are marked right. The
  settings block is drawn with placeholders and gets the form when `tabbedPanel()` resolves.
- USSD: the same for its settings block (`smssettings.panel('ussd')`).
- GPS: the map box, reading tiles and Receiver block are there before the first `status`
  (see [gps.md](gps.md)).
- Buttons: the header is drawn with placeholders; the button, LED and service lists fill it.
- Settings: `load()` waits only for uci. After the form is rendered, the installed app and APN
  database versions fill the update card (`update.sh version` reads the apk/opkg database directly
  instead of two package manager runs), the service list (`buttons.sh services`, no subshell per
  init script) extends the service monitor selects, the USB device list replaces the placeholders
  of the device blacklist, and the uhttpd row appears with its value (and stays out when uhttpd is
  not used). A value that arrives late is not a user edit: the autosave signature (`formSig`) is
  moved along with it when the form was unchanged.
- AT: the modem list is asked in parallel with the command files instead of after them.

## Busy overlay

`modemtabs.setBusy(selector, msg[, safetyMs[, progressSec]])` and `clearBusy()` cover a block while the modem re-enumerates (30–60 s). It is used by the Network page and by eSIM. `progressSec` shows a progress bar styled like the metric bars. It fills by expected time, stops at 97%, and completes to 100% when `clearBusy` is called. Spinner and progress bar are mutually exclusive. Styles are in `modem.css`. `_busyCss` is an intentionally empty stub kept for existing callers. `5gdetail.js: setModemBusy` is the card-level variant. `pollData` clears it once registration or signal is back, but not before a minimum hold time. Right after the command, the modem still looks alive, and the next poll would have cleared the overlay too early.

## Network page (5gdetail.js)

### Load and page identity

- Render-first: `load()` does not block on `mmindex`, `5gmodem.sh json`, `mmcli -K` or `ttl.sh`. Previously the page stayed blank for about 0.7 s or more. The skeleton renders at once, and the first poll fills it. `mmIdx` is fetched in the background, because only the lazy band block needs it.
- Warm start: `5gmodem.sh peek [path]` returns the last snapshot of any age (about 10 ms, no port, no lock). It is applied on a macrotask after render, because the DOM is not attached yet while `render()` runs. An empty peek is not applied over the skeleton.
- `pageModemPath` order: sessionStorage tab, then the `path` from peek (read from the router config), then the uci cache. `uci.js` keeps its own config snapshot, which could still hold the previous `active_modem`.
- The pinned path is used only if a section with that `path` exists **and** the path is in `listmodems`. A removed modem's section is parked and loses `path`, which caused a `not_active` reload loop (2026-07-31). A phone in tethering mode has a section with a matching path but is not a modem, so the page stayed pinned to an empty card across F5 (2026-08-03).
- `applyMetrics` skips snapshots for another modem (`not_active`, or a path mismatch). A report with two T99W175 showed the neighbour's data in the card of a modem without a SIM (07-30). After several foreign ticks in a row, the active modem was changed elsewhere: the page clears the remembered tab and reloads. Without clearing it, the reload loop never ends.
- The SIM menu modal and every metrics call also use `for=<path>`.
- Case LED controls live on the Modem page. After rendering, `fillLeds` uses `fs.exec` to request the same detection result as the LED service. Desktop Web skips this request.

### Polling

- The poll is always registered, even if the peek snapshot had an error. Earlier, `poll.add` sat inside `if (!json.error)`, so a busy modem at page open froze the page until F5.
- `5gmodem.sh cached <ttl> for=<path>` reads the shared snapshot. Only one process talks to the port. A page, a second browser and `5gtop` polling at once took 13.4 s per poll instead of 3.8 s. `sessionwatch` refreshes the snapshot while a page is open (presence marker, every ~5–6 s), so a tick usually costs about 90 ms. The ttl is 10 for AT modems and 6 for MM, as a fallback if the watcher is dead. A fixed `cached 4` made each tick run a full collection (1.3–1.8 s CPU).
- `align.js` asks for exactly the freshness of the selected interval (at least 1 s, because age is counted in whole seconds from `/proc/uptime`). A fixed `cached 4` made the interval field meaningless for antenna alignment (2026-08-26).
- Never overlap requests. A slow poll queues in rpcd, which kills calls at 30 s ("XHR error"). Skipping a tick is harmless. The same guard is used for `loadSimSlots`.
- An empty response (busy rpcd) or broken JSON skips the tick. An `{"error":"busy"}` snapshot has no metric fields. Guard every `.includes`/`.length` on metric fields, because one `undefined` aborted the whole tick (2026-09-12).
- `simslot.sh` and `bands.sh` start after the first successful poll tick (`afterFirstPoll`), with a 1.5 s safety timer. Fixed 400/600 ms timers made them hit `at_lock` during the first full poll.
- The band block is refreshed by a single scheduler, every ~3 polls (`_bandsPollN`) and only when expanded. Background band changes (restore after reboot, proto auto-apply) do not notify the page. A second refresher only doubled requests and redraw races.
- `align.js` takes the click rate for sound feedback from `au.curSinr`. `st` has no such field, and reading it played clicks at the SINR=0 rate.
- `align.js` layout: header card (base station, sector, EARFCN; mode, band and MIMO badges; SINR quality pill; sound button and interval on the right, a row under the card on phones), four quality tiles (SINR larger, with the change since the previous reading), the SINR chart next to the MIMO grid, the best-cells table (target row marked), and two collapsible blocks: Sound (volumes, custom sound, preview) and How to use it. Without a stored choice the instructions are open until the first reading arrives, then fold without storing anything. The chart is redrawn by a ResizeObserver, so it is not drawn at zero width.

### Render stability rules

The scroll jumps on proton2025 had several independent causes. Rules:

- **`sameRender(el, sig)`**: rebuild a container only when its data signature changes. `innerHTML=''` empties the container for a moment, document height drops, the browser **clamps** `scrollTop`, and the scroll stays clamped after the content returns. It was hard to find: height looks constant to measurements, no JS touches `scrollTop`, and `overflow-anchor: none` does not help, because this is clamping, not anchoring. It applies to band rows, SIM slots, the temperature, the mode line (rebuilding it also reset native tooltip timers, so tooltips never appeared, 2026-08-19) and the 4cells button. `data-sig` lives on the element: if you write plain `textContent` into a sameRender element, clear its signature or it will never be rebuilt.
- **`setRowVisible(view, hasData)`**: a row that has ever had data is never hidden again, and the last value stays. An empty field almost always means an AT port collision (metrics share the tty with SMS, slots and profiles), not a missing parameter. A row that never had data is hidden after 3 empty polls.
- Tables keep a constant structure. The CA table has pre-drawn PCC/SCC1..4 rows, and SCC rows that never had data are hidden. The neighbour table grows to the maximum row count ever seen: XMCI on L850/L860 reports 1, 2 or 0 neighbours on consecutive polls. Extra rows keep their last values, because a text dash is shorter than a bar cell and would shrink the row. The antenna port table rebuilds its skeleton only when the **port numbers** change. Its signature once included live levels and rebuilt the table on every tick.
- `paintMetricCell` updates existing nodes so the CSS width transition animates. On proton2025 it uses the theme's `.cbi-progressbar` (24px pill with the label inside, from `title`). Elsewhere it draws a thin bar under the number: bootstrap's progressbar puts its label 1.4em above the bar.
- Single-line bars follow `caQuality`, the same function that colours the number. Antenna levels around -130 dBm and below mean "no antenna" (an unconnected LM960 port gives -134), so they get their own label.
- The CA block's visibility follows the connection (`pband` present, debounced), not the component count.
- The "keep scroll at bottom" helper was removed. Measurements showed page height stayed constant and that helper was the one moving the scroll.
- `display:flow-root` on the card header contains the floated protocol chip. Without it, the float leaked into the status row on bootstrap.
- Elements floated right in the header stack right to left in DOM order. To put the vid:pid chip left of the protocol chip, append it **after** the protocol chip (`renderVidPid` runs last). The same applies to the USB-drop icon.

### Card content notes

- `formatModeDisplay`: the phone-style label (LTE→4G, LTE-A→4G+, HSPA→H+, UMTS→3G, EDGE→E, GSM→2G) and `4G | B1 (2100 MHz)` change only the display. Raw `json.mode` still drives band parsing and the 4cells link. Calling it twice gives the same result.
- `json.bandwidth` is a fallback when the band string has no `@NN MHz`.
- The mode line also shows configured but deactivated SCCs as dimmed chips. There is no de-duplication by band name: intra-band CA (B7+B7, EP06 on MegaFon, 2026-08-22) needs one chip per carrier. Band matching uses word boundaries (B4 vs B40).
- MIMO badge: `MIMO N×N` from `pmimo` (real rank). Otherwise `RX N/M` from antenna levels. Telit `rxdiv` wins over the port count, because `#LAPS` lists 2 ports with 4 receivers.
- Missing RSSI shows a dash. `j.signal` (percent) used to be substituted for it. No measured antenna port also shows a dash, not `MIMO: 0x0`.
- With Pro off, both layouts keep the shared modem summary and connection status visible without a disclosure button. The dashboard widgets stay hidden until the user returns to full view.
- The "weak signal" hint in simple view uses the same CSQ percent as the icon. RSRP is only a fallback, because the two scales legitimately disagree (Compal: 77% from RSSI -66 with RSRP -116). It hides with hysteresis.
- Temperature is normalised to one `°C`; two chained replaces used to produce `°°C`. Compal RXM-G1 has no temperature command, only `+CEITHERM` throttling level 0–3, shown as a word. LM960 gives both (`#TEMPSENS=2`, `#TMLVL?`). Level 0 is not printed.
- The phone number sticks across empty reads (port collision), but resets on IMSI change.
- Connection time: the base is `conn_time_sec + json.age`, re-anchored only when it drifts by more than 3 s (a real redial), with a local 1 s tick in between. Without the age correction, cached snapshots made the counter lag and jump (2026-08-16).
- Interface IP and external IP share one line. If both are equal (public IP), only the flagged external one is shown. The external IP is fetched **through the modem** (`extip.js`), because the default route may be another uplink.
- Stale indicator: an hourglass icon in the header when the snapshot is older than 10 s. The age is shown in the tooltip only.
- A USB-drop icon appears at 3 or more drops in 10 minutes. A single drop happens during a normal recovery reset. Three in a row is almost always power (two Cudy TR3000 reports, 2026-08-09).
- A connection stage text replaces raw netifd log lines while there is no IP. The enumeration counter is appended to every waiting stage.
- The 4Cells link and GPS serving-station match share the modem's radio technology and PLMN. LTE and NSA use the LTE eNB ID, with the upper bits of the LTE CID as a fallback. UMTS uses the low 16 bits of CID and the LAC. GSM uses the CID. The button appears for supported technologies when the current snapshot supplies the fields needed for the link.
- Modem absent: `Device not found`, or a stale snapshot (age ≥ 30) whose modem the bus does not confirm. A stale snapshot alone is not enough: with two modems the queue can delay a live one. `onbus=1` with `hasports=0` is a non-modem device such as a tethering phone, so "modem not connected" is the wrong message there. A localStorage flag lets a modem-less router draw the dashed card immediately.
- HiLink rows that can never be filled (TAC/LAC, CA) are removed in the poll loop, not in render, because the loop would show them again.
- The HiLink debug switch goes through `autosetup`. The page reloads when `cached` shows the switch has finished (`backend != hilink` with `at_debug=1`), capped at ~55 s. A blind 25 s reload landed in the middle of the ~34 s 14dc→1566 switch.
- The modem reboot has a soft mode (CFUN=4→1, no re-enumeration) and a hard mode (CFUN=1,1). The hard-mode progress cap is 90 s (reboot plus redial). Power reboot is shown when `reboot_modem.sh haspower` reports a GPIO. Otherwise a USB port reset is offered: on Almond 3S (MT7621) `modem_reset` is mini-PCIe `#PERST`, which USB modems ignore, and xHCI has no per-port VBUS.
- TTL apply sends the configured IPv6 values when the IPv6 fields are not rendered. `ttl.sh set` treats an empty value as delete, and the configured hop-limit was being erased (2026-09-12).
- `this.error()` does not exist on `baseclass` (use `L.error`). Calling it threw again inside the handler, so the stopped poll never resumed.

### Band management glue

- `bandsui.loadBands` (`bands.sh mgmtinfo`) is the single entry point. The backend decides between mmcli and vendor paths. Calling both loaders made the vendor path hide rows the mmcli path had just shown.
- `mmIdx` empty means MM does not manage **this** modem (`mm_index_for_path` matches the sysfs path). Never fall back to `any`: on an FM350 outside MM, `any` showed E3372 bands and would have written to the wrong modem.
- `ifaceProtoIsMM` comes from `iface_proto`, not `protocol`. `protocol` is the data channel, which is `mbim` for Compal under MM. It is updated live on every tick.
- A forbid flag from `bands.sh` (profile `_BAND_VIA=mmcli`, interface on a kernel proto, modem hidden from MM) blocks the mmcli path. Without it, `mmcli -m any -K` hit a foreign modem.
- `readonly=1` means state is readable (direct qmicli) but writes need MM. `takeover=1` means writes temporarily hand the modem to MM (Compal in MBIM), with a warning first.
- The band block state resets when the hardware key (model + vid:pid) changes on the same path.
- `mmcli --set-current-bands` replaces all technologies at once, so utran/cdma bands are preserved.
- 3G rows: `hasMm3g` keeps the modemband path from hiding rows filled by mmcli (Huawei E3372). Clearing goes through `renderBandToggles([])`, which also updates `data-sig`. FM350 once showed the previous modem's 3G bands.
- After a band apply, read with `force` (`jsonrefresh`), because the normal path serves a 300 s cache.
- Switching to ModemManager from the hint does not pass an APN, because an empty APN in `mkiface.sh` means keep the current one.
- A non-modem device (tethering phone) gets no "switch to ModemManager" hint.
- L850/L860 XMM switch (`modemswitch.sh xmm`: `GTUSBMODE=0` + `CFUN=15`) is a dormant fallback. These modems expose bands in MBIM.

### SIM slots and SMS envelope

- Slot buttons appear only when the modem has two or more slots (`AT+GTDUALSIM` or MM `sim-slots`). Addressing uses `for=<path>`.
- Slots are re-read when the IMSI changes, plus a rare safety tick (every ~12 ticks). `simslot.sh` has a 300 s router cache, so repeats are cheap. Until slots have been seen once, retry every other tick and never give up. A hard stop after 6 early attempts hid the buttons forever if the modem was re-enumerating (2026-08-04).
- After a switch, `pollSlotUntilSwitched` stops at the first answer that shows the requested slot active. Seven fixed timers made up to 13 port visits.
- A transient `{"error":"no device"}` keeps the last good list.
- Empty slots are marked but stay clickable. A user may insert the card later, and on MV31-W with an eUICC, a disabled SIM1 could not be reached at all. The active slot is also marked when empty: MM reports slot 1 active on a modem without a card. Protection against lpac switching slots during MBIM eSIM operations is in `esim.sh` (`_mbim_slot_get/_mbim_slot_restore`).
- The unread SMS envelope uses `smsbridge.sh newcount for=<path>` through `fs.exec_direct`. `read_direct` uses cgi-download, which the ACL rejects with 403.

### Simple view and collapsible blocks

- Collapsible blocks animate a grid track from `0fr` to `1fr`, because content height is unknown. State is kept in localStorage. Collapsed blocks do not poll.
- Simple view is the same card with a `body.sc-simple` class and `!important` CSS rules. Inline `display` is owned by the page logic. Rewriting it directly would restore the wrong state when leaving the mode.
- The `5gmodem.sh hist` reader keeps the original eight PCC fields. An optional ninth field holds lists of slot, RSRP, RSRQ, SINR, RSSI, PCI, channel and band. Points carry an age, not a timestamp, because the router has no RTC and its clock disagrees with the browser.
- An optional tenth field contains modem temperature, receive and transmit counters, and connection uptime. Field nine is an empty array when this sample has no secondary carriers. The traffic widget shows cumulative totals beside two graphs of rates between consecutive samples. A counter or uptime reset starts a new rate curve.

## modemtabs.js page fade

`renderBar` also removes the entry-fade class after the animation. Leaving the class on would block later transitions on the same container.

## SMS composer (sms.js, formerly sendsms.js)

- The SMS transport (sms_tool / sms_tool_mm) is chosen by `smsbridge.sh`. The page does not know it.
- The character counter never truncates text. Long messages are supported: the bridge splits UCS2 into 67-unit parts with concatenation UDH (`smspdu.sh`), and sms_tool handles GSM-7 multipart. Changing the encoding only converts the text to GSM-7.
- Buttons restore their own previous `disabled` state. Enabling every button on the page also enabled intentionally disabled ones in the SMS settings panel.
- The country prefix is added at send time, and only to 10-digit national numbers. Prefilling the field turned service number `000100` into `7000100` (MegaFon, 2026-08-20).
- The send mode comes from the `ui.ComboButton` value (second handler argument). The label text never matched in translations, so "send to number" went to the whole phone book.
- Contacts are parsed pairs kept in JS. `ui.Dropdown` has no `.value`/`.options`, and both the widget and the broadcast loop use these pairs.
- The broadcast log is its own variable. It used to write into an undefined `res` and threw synchronously, outside `.finally`, which left the button locked forever.
- The format hint is an inline block, not `ui.addNotification`, which draws a global banner over the tabs. Closing it calls `modemswitch.sh hidenumberhint` instead of `uci.set/save`, so no "unsaved changes" banner appears.

## 5gstats.js

- Uses its own small canvas renderer, with no CDN, because routers may be offline. The canvas is sized in physical pixels (`devicePixelRatio`). Geometry is stored on the element (`__chart`) for hover lookup. Fill and line share the same quadratic-midpoint path, so the gradient never crosses the line. Cubic splines overshot.
- Hover redraw must pass the same options as the normal draw, or a fixed 0..100 scale is lost.
- A hidden card has a zero-width canvas. `drawChart` does not draw at zero size but keeps its arguments on the element (`__args`); a ResizeObserver redraws each canvas once it gets a size (card shown, block expanded, window resized). Cards are made visible before drawing.
- `redraw()` finds its targets by id, so the first refresh runs after LuCI has inserted the page (`setTimeout 0`), not inside `render()`.
- Layout: header card with this month's traffic as the main line (total, then received/sent under it) and a row of controls: the "Collection" switch (the `show_stats` flag of Settings, saved the same way: `uci.set` + `uci.save` + rpc `uci commit 5gmodem`, then `modemtabs.refreshGateTabs()`, so switching it off hides the tab as in Settings), "Keep after reboot" (`stats.sh setconf persist=`, on by default) and "Collect in background:" Off / every 5 minutes / every minute (`setconf bgpoll=`; unset means every 5 minutes, `0` means off), a segmented control styled like the SMS view switch. A second row, "Store in:" (`setconf path=`, shown only while storing is on, the explanation is its tooltip) and "Reset statistics". The explanations are the controls' tooltips; the write location is the tooltip of the persist switch and becomes a warning line only when the drive is not mounted or there is nowhere to write. Pill: collecting, paused (collection off), drive not mounted. A switch flips at once, is disabled while its save runs (the 10 s refresh does not touch it then) and goes back if the save fails. Below: four tiles of one shape (name, value, bar, footer: latency, signal, RSRP with SINR in the footer, temperature; there is no traffic tile, the month is in the header), the charts as cards of one structure (title, 160 px canvas, legend with the latest value): latency, signal, RSRP, SINR, temperature, two per row, an odd last card spans the row (`tg-stats-wide`). Then monthly traffic as cards per SIM or interface (newest month first, delete button per card). With no points at all, one empty-state card replaces the charts.
- The traffic cards and legends are rebuilt only when their data signature changes (`data-sig`), not on every 10 s refresh.
- Traffic rows are keyed `sim-<iccid>` or by interface name. A bare `sim-...` key with no label is shown as `ICCID: ...`, and the number formatter is not applied to it. The operator label `op.<key>` is stored per card on the router.
- While the page is open, it triggers collection every 10 s. The background collector runs every 30 s.
- One refresh is one exec: `stats.sh bundle tick` (the first render reuses `bundle` from `load()`). If the backend answers with a usage error (older `stats.sh`), the page switches to the old `tick`/`list`/`series`/`traffic` calls until reload; a failed exec does not trigger the switch.

## buttons.js

- Buttons and switches come from DTS `linux,code` / `linux,input-type` (EV_KEY = button, EV_SW = switch). The backend is `buttons.sh`.
- Layout: a header card in the Network-page layout with the count of configured buttons and "+ name" for the ones not added yet; one card per button with the name, a type badge and a segment for the state (Pressed/Released, Switch ON/OFF for a switch). Command on the left, LED chips on the right (click cycles: not touched, on, off). Styles are in `page-buttons.css` (`tg-btn-*`); the command terminal keeps the `btnterm` styles of modem.css.
- Save is one exec: `buttons.sh save <button> field=value ...` (was 7-9 `set`/`setleds` calls). Every field name is checked against the `set`/`setleds` options before anything is written, values are passed as argv and never evaluated, there is one `uci commit`, and LED detaching plus `led reload` and the LED resync run once after it. An older `buttons.sh` answers with a usage error and the page falls back to the per-field calls below.
- Per-field saves run **sequentially**. Each `buttons.sh set/setleds` call does `uci set` plus `uci commit`, and commit clears the delta: a parallel write between read and clear was lost while `Promise.all` reported success. Two parallel `setleds` also restarted `/etc/init.d/led` on top of each other. `btntype` is not written, because nothing reads it and every commit is a flash write.

- Bootstrap's help icon (`.cbi-value-description::before`, absolute, 1em) sits at the top of the first line box. With the 18 px line height of a 13 px description it was 2.5 px above the text. On our pages it is moved down by `calc((1lh - 1em) / 2)`, with `.19em` as a fallback for browsers without `lh`. Checkbox rows hide the icon (see the flag-row rules).


## Hidden-tab background polling (2026-11-07 audit)

Automatic metrics, inbox, statistics, uplink-list, ping/service-widget and external-IP polling returns immediately while `document.hidden` is true. The registered poll functions remain in place and resume at their normal interval when the page is visible. Explicit user actions and router-side sessionwatch, SMS forwarding and recovery continue to use their existing paths. This avoids keeping modems busy merely because a desktop or phone left a LuCI tab in the background.
