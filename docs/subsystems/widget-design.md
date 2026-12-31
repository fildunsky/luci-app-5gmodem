# Widget design for the New layout

LuCI and standalone Web use the same components. The layout uses the ideas of
[grid spans](https://lvgl.io/docs/open/common-widget-features/layouts/grid)
and [state styles](https://lvgl.io/docs/open/common-widget-features/styles/overview)
from LVGL, and [grouping related controls](https://www.home-assistant.io/blog/2024/03/04/dashboard-chapter-1/)
from Home Assistant. The dimensions below belong to 5gmodem. The implementation
uses CSS Grid, container queries and the existing view code.

## What stays in place

1. Keep the current modem and view controls above the widgets. Put page actions
   first, then layout, Pro and privacy. On narrow screens shorten the actions
   to icons with accessible names. Keep the privacy control at the end.
2. Use the same full-width modem summary on each page. Pro controls detail
   independently of the layout. Put signal graphs in Network, outside the summary.
3. Put priorities first by default. Keep them there when the user resizes a
   neighbouring widget. Allow an explicit move, including by touch with the
   arrow controls. Each ping target, service and speed test has its own card.
4. Put History last by default. Insert newly available controls above it
   when it is still last. Respect a manually chosen position.

## One editor on Network

Use Customize to move, size, hide and restore widgets in New. Keep the
block arranger and its router settings in Classic. Start from the existing
order of sections and the existing visibility settings. Cancel or switch
modes to discard the current preview.

Save the Pro and simple layouts separately on the host. LuCI uses
`/etc/5gmodem/widget-layouts`, included in upgrades that keep settings.
Standalone Web uses `widget-layouts.json` in the server's data directory.
Package updates leave these files in place. All browsers using the same
host share the widget order, sizes, styles and visibility. Pairing a router with
Web keeps the two hosts' settings independent.

When New opens, import a valid legacy browser layout only if the host has
never saved that mode. A reset to automatic layout counts as a save.
Check the host again when the tab becomes visible. If someone saved the
same mode during an edit, keep the preview and offer Cancel to load the
latest layout. Save the widget key, size and optional style. A zero size
marks a hidden widget that would otherwise be added automatically.

## Readout styles

Auto keeps the original size-dependent design. A style belongs to one widget
and stays selected when the widget moves or changes size. In Customize, select a card or its size button to open one editor. Keep the
preview visible while editing size, style and position. On phones, use the
same controls in a bottom sheet. Allow keyboard navigation, dismiss with
Escape and keep Undo available until Save or Cancel.

| Widget | Choices in addition to Auto |
| --- | --- |
| Signal and temperature | Ring, Segments, Numbers |
| Antennas and carriers | Segments, Numbers |
| Traffic and connection time | Numbers |
| Signal chart | Line only |

Use the existing quality thresholds for signal readings. Temperature uses
a 0–100 °C scale. Keep the actual reading and unit visible even when the
scale reaches its limit. Leave the track empty when no reading is available.
In Segments, round the fill to the nearest whole cell. Horizontal tracks
have 20 cells and fill from the left. Vertical tracks have 10 cells and
fill from the bottom. Resizing must keep each cell entirely lit or empty.

The host accepts a suffix on a visible size only for styles supported by the
widget. For example, `rsrp=4` uses Auto and `rsrp=4-ring` selects Ring.
Keep the style lists in `dashboard.js`, `widget-layout.sh` and `luci_host.py`
in sync. Existing layouts need no migration.

Simple starts with enabled network cards and shows connection status in
the modem summary. Offer traffic, connection time, temperature, antennas
and a signal graph as additions. Keep restart controls, band selection,
cell locks, detailed radio readings and TTL in Pro.

## Size by available space

The desktop grid has four columns, each split into two tracks. Keep the
leading network controls above the modem. Place priorities on the left
and compact checks on the right, with spare space between the groups.
An x2 ping uses 100–118 px and an x2 service uses 120–134 px. Adding or
removing a connection changes the width of the priorities group. The
checks keep their sizes and wrap in display order. Wider widgets retain
their chosen spans. At 980 px and below use four tracks in total and
give priorities a full row.

Below the modem, fill each row in the user's order and distribute spare
tracks before starting the next row. Expand regular cards first.
Preview and display use the same widths. Like
[GridStack](https://gridstackjs.com/doc/html/classes/GridStack.html#save),
keep a single layout across screen widths. Saving on a phone preserves the
chosen sizes even when the screen temporarily requires wider cards.

On desktop, if an x8 table, band control, comparison or history card
starts a row, place the next three or four eligible x4 cards beside it
in two rows. With three, the last fills the lower half of that space.
Leave priorities and antennas out of these groups. Keep the user's
sequence even when a later card could fill an earlier gap. Below the
desktop breakpoint, put the smaller cards below the wide section.

| Choice | Desktop tracks | Information to show |
| --- | ---: | --- |
| x1 | 1 | Half height for pings and services. |
| x2 | 1 | Identity and value. Omit history and decorative icons if space runs out. |
| x4 | 2 | Identity, value and short status. Wrap long addresses. |
| x8 | 4 | Group related values and show available history. |
| x12 | 6 | Separate the measurements into labelled groups when space permits. |
| x16 | 8 | Extend graphs and distribute groups across the row. |

Use the content to determine height. Align adjacent cards to their grid
cells. Editing previews the actual layout with the same breakpoints.
Preserve focus and existing actions when the user changes width.

Align ping readings, service status and addresses under the name. Crop
the large background icon at the left edge, keeping the lettering clear.
Pair adjacent x1 checks in display order,
top to bottom. Allocate one column per pair when fitting the grid.
Keep each destination independently editable and preserve enough height
for wrapped labels and service controls.

### Available sizes

| Widget | Sizes | Use of additional space |
| --- | --- | --- |
| Priorities | x4, x8, x16 | At 490 px of usable width, lay out the existing connections in columns of at least 230 px. Retain the same order, drop slots and selection rules. |
| Ping | x1, x2, x4, x8, x16 | Keep the current latency visible. At half or full size, draw the recent successful samples when space permits. From 490 px show their minimum, mean and maximum. |
| Service | x1, x2, x4, x8, x16 | Put status and address below the name on narrow cards. Keep the existing profile selector and panel action. |
| Speed test | x2, x4, x8, x12, x16 | See the example below. |
| Signal and temperature | x2, x4, x8, x16 | At x2 fill the space below the reading with a vertical meter. Keep number and unit together. Add a trend from x4 and a summary from x8. Use only samples for the selected device. |
| Traffic | x2, x4, x8, x16 | Show totals in both directions. Each graph represents rates derived from adjacent counter samples. From 300 px arrange directions side by side. |
| Connection time | x2, x4, x8, x16 | Use a compact timer. At half or full size with at least 300 px, separate days, hours, minutes and seconds. |
| Antennas | x2, x4, x8, x16 | Keep antenna selection and receive diversity with the receiver readings. Use vertical meters at every size. On x2 put extra branch measurements behind a disclosure. |
| Neighbour cells | x8, x16 | Switch from labelled groups to aligned columns at 760 px. Keep the existing lock controls. |
| Compare LTE cells | x8, x16 | Keep the current selection, running job and result table when moving or resizing the widget. |
| TTL and restart | x8, x16 | Pair visible controls in the default order. Give a lone control the remaining space. Keep TTL on OpenWrt only. |
| Frequency management, cell information and full history | x8, x16 | Include these in the Pro grid. Put the editor controls above long forms and tables. |
| Carriers and history | x8, x16 | Repeat field names under 760 px of carrier width. Keep carrier selection, history controls and sample count accessible. |

## Shared appearance

Use the variables at the top of `page-design.css`. Change them there when
adjusting a whole group of widgets.

| Role | CSS variables | Rule |
| --- | --- | --- |
| Grid | `--db-gap`, `--db-card-pad` | 14 px gaps and 17 × 19 px padding. At 700 px and below use 10 px and 12 px. |
| Network controls | `--db-check-height`, `--db-check-pad` | 68 px minimum including the border, 10 × 13 px padding. Allow tighter padding on narrow cards. |
| Hierarchy | `--db-check-title`, `--db-check-caption` | 14 px primary label, 12 px secondary text. Keep numbers aligned and units next to values. |
| Surface | `--db-sheet`, `--db-line`, `--db-round`, `--db-depth` | One surface and a single 1 px outline. Use the LuCI theme radius or the Web radius. |
| State | `--db-active`, `--db-warning`, `--db-muted` | Use the theme accent for selection and actions. Pair status colours with text or icons. |
| Traffic | `--db-download`, `--db-upload`, `--db-meter-height` | Green down, blue up, directional arrows and a 4 px progress track. |

## Speed test example

The entire card is a single button. In the idle state show the gauge,
service name, rates and available address. During a test the gauge becomes
a stop symbol. Place progress along the bottom edge, outside the readings.
Keep the action available from the keyboard. Hover and focus may tint the
surface without moving it.

OpenWrt and Web default to Full, with 15 seconds per direction.
Quick measures up to 25 MB down and 4 MB up, with a 12-second window per
direction. In Quick mode show the greater of elapsed time and the fraction
of the byte budget already transferred. Site discovery can add time.
Web includes a run number so two equal results between polls stay distinct.

Proton keeps its native horizontal signal bars with readings inside them.
Other themes and Web show the reading and a separate thin track.

On x2 and x4 speed cards keep the title at the top and the address at the
bottom when known. Share the space between them across the two directions.
Below 260 px stack the rates. At 260 px and above use two labelled columns.
Keep the progress track separate from the readings.

In every size, use one title slot for the service name, stop action and
failure message. Reserve space for both readings, the address and any
supported traces before the test starts. Growing numbers, a late address
and the first graph samples must leave all readings in place.

For x8 and larger speed cards use the following breakpoints.

| Container width | Arrangement |
| --- | --- |
| Below 405 px | Stack title, rates, address and available traces. At 144 px or less omit the gauge and stack the two rates. |
| 405–509 px | Name and address on the left, paired rates on the right, available traces below. |
| 510 px and up | Use the centre for available traces. Keep the paired rates on half-width cards. |
| 650 px and up, x12 or full | Give each direction its own caption, value, unit and available trace. |

## State and verification

- Use the existing data owner. For network controls this is `netpri.js`.
  Render a trace only when at least two samples exist. Changing layout or
  previewing a widget must never trigger a probe, dial or speed test.
- Keep unavailable, failed, waiting and measured values distinguishable.
  Drop stale values on a modem change. Apply the same privacy selectors
  to every size and re-render.
- In the editor make live actions inert. Save persists the layout.
  Cancel restores the original order, sizes, styles and visibility.
- Check import, reset, invalid data and concurrent saves with
  `test_widget_layouts.py` and `desktop/linux/test_web.py`.
- Run `test_modular_view.cjs` and `test_dashboard.cjs` in
  `luci-app-5gmodem/tools/issue-regressions/`. Check mobile and desktop,
  light and dark colours, both layouts, Pro on and off, long labels,
  IPv6, empty data, live readings and a single start/stop per click.
