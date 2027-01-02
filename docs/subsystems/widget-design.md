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

If the modem disconnects during editing, keep the full draft and Undo
history. Hide the radio widgets until a modem returns. Moving or resizing
the remaining cards uses their visible order. Save keeps edits to hidden
radio cards and respects widgets removed before disconnection.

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

In New, Appearance controls the modem card tint and default meter style for both
modes. Store them in the optional third record on OpenWrt or the `look` field
on Web, with an independent revision. A missing record defaults to `soft-auto`.
The gradient follows the radio technology. The lamp and verdict still show
connectivity, including restricted access.

Use the same four choices in Customize and Appearance. The stored values
are `auto` (continuous), `bars` (segments), `ring` and `value` (numbers).
Preview a change in Customize before saving. Undo and Cancel restore the
previous preference. Changing only this setting keeps the layout revision
and the inherited phone layout. Preserve the card tint, palette and fields.

Auto inherits the meter preference where supported. Other widgets retain
their size-dependent design. An explicit style belongs to one widget
and stays selected when the widget moves or changes size. In Customize, select a card or its size button to open one editor. Keep the
preview visible while editing size, style and position. On phones, use the
same controls in a bottom sheet. Allow keyboard navigation, dismiss with
Escape and keep Undo available until Save or Cancel.

| Widget | Choices in addition to Auto |
| --- | --- |
| Signal | Ring, Segments, Numbers, Smooth, Reference |
| Temperature | Ring, Segments, Numbers, Smooth |
| Ping | Histogram |
| SIM traffic limit | Rings or a scale with a billing day marker |
| Current speed | Scales or chart, optionally keep at least 10 Mbps in view |
| Antennas | Ring, Segments, Numbers, Smooth, Range |
| Carriers, Cell / Signal Information, neighbour cells and LTE comparison | Ring, Segments, Numbers, Smooth |
| Traffic and connection time | Numbers |
| Signal chart | Line only |

Reference stores a serving-cell reading in page memory. Compare in dB and
discard the reference on a modem, SIM, cell or radio technology change.
Keep measurements and SIM identifiers out of layout records and exports.
Histogram uses the existing per-target ping samples. Its dotted line marks
the average and its highlighted columns mark the peak. A compact histogram
uses the existing short height with an independent style, such as
`ping-abc=2-histogram-h1`.

Current speed and SIM traffic limit are optional in both modes. Reuse
Traffic counter deltas for both directions on one scale. Stop at a counter
reset. Read only the selected SIM's plan from Statistics, including the
billing day. The outer ring shows usage and the inner ring shows the day
of the cycle. Read monthly totals at most once per minute while displayed,
only with a configured limit. Discard pending results on a SIM change.
Neither widget changes connectivity or starts a speed test.

The cell widget controls CSQ and all serving-cell readings without a separate
tile. For example, `cell=8-ring,neighbors=16-value` shows CSQ with a ring and neighbouring
cell measurements as numbers. Auto follows the host preference on each poll.
Statistics, antenna alignment, GPS and SMS storage also follow the host
preference. Timers and progress indicators for running actions keep their
existing behaviour.

Use the existing quality thresholds for signal readings. Temperature uses
a 0–100 °C scale. Keep the actual reading and unit visible even when the
scale reaches its limit. Leave the track empty when no reading is available.
In Segments, round the fill to the nearest whole cell. Horizontal tracks
have 20 cells (10 in narrow table columns) and fill from the left. Vertical tracks have 10 cells and
fill from the bottom. Resizing must keep each cell entirely lit or empty.

The host accepts a suffix on a visible size only for styles supported by the
widget. For example, `rsrp=4` uses Auto and `rsrp=4-ring` selects Ring.
Keep the style lists in `dashboard.js`, `widget-layout.sh` and `luci_host.py`
in sync. Existing layouts need no migration.

Simple starts with enabled network cards and shows connection status in
the modem summary. Offer traffic, the SIM limit, current speed, connection time, temperature, antennas
and a signal graph as additions. Keep restart controls, band selection,
cell locks, detailed radio readings and TTL in Pro.

## Size by available space

The desktop grid has four columns, each split into two tracks. Keep the
leading network controls above the modem. Place priorities on the left
and compact checks on the right, with spare space between the groups.
Start priorities, pings, services and the speed test at x1 in both modes.
Use x1 for newly added destinations and after a reset. Keep explicit
sizes from earlier layouts. At x2, each uplink takes 132–150 px on desktop
plus room for a local-only status. The group retains its original storage
code `route=4`. At x4, `route=4-wide` reserves up to 186 px per uplink.
The x2 speed test takes 160–174 px outside the thin strip.
An x2 ping uses 100–118 px and an x2 service uses 120–134 px. Adding or
removing a connection changes the width of the priorities group. The
checks keep their sizes and wrap in display order. Wider widgets retain
their chosen spans. At 980 px and below use four tracks in total and
give priorities a full row.

Below the modem, fill each row in the user's order and distribute spare
tracks before starting the next row. Expand regular cards first.
The main layout applies at every width by default. At up to 700 px a saved
phone layout takes precedence. Edit either layout from either screen.
On desktop, preview phone tracks at up to 390 px. Use main layout restores
inheritance on Save. Each of the four combinations of screen and Pro mode
has an independent revision. OpenWrt stores optional phone records after
the appearance line. Web uses the same keys in the host JSON file.

Dragging a card onto another swaps the two positions. Earlier and Later
move one position. Drag the bottom corner to preview a new width and
height in a single undo step. Height specifies a minimum. Readings
stretch to the bottom of their row even with a saved height. For forms,
antenna controls, carriers and native tables the content sets the height.
Offer only horizontal resizing there. Allow an old custom height to be
cleared. An optional suffix `-h1`, `-h2` or `-h3` follows
the style. The compact x1 format already carries its height. An optional
`-fit` on antennas or carriers hides the card until readings or additional
carriers are available. Keep the card accessible during editing.

Templates and imported files replace the draft only. Export the visible
layout as JSON with schema `5gmodem-layout/1`. Rebind checks by position
within each kind on import. Do not export target names or measurements.

When all leading network controls use x1, show each interface, check
and speed test in one 44 px high row. An x2 speed test can share the
same row at a wider size. Wrap whole cards on narrow screens.
With a wide speed test and x1 priorities and checks, align two uplinks
with the pairs of checks. Let x12 take the remaining width. Keep x16
on its own line.

On desktop, stack consecutive shorter controls and readings beside an
x8 table. For a run of x8 modem controls, use the rendered height of
the original content to choose pairs or groups of three or four. A tall
form can span up to three shorter rows. Use a full row for a remaining
card or a pair with very different heights. A resize observer adjusts
these groups when data arrives. Preserve the order, saved sizes, native
elements and the separate strip above the modem. At tablet and phone
widths, x8 forms each take a full row.

The saved width is the starting size. In the editor, indicate when the grid
expands a card to fill space or gives it the whole row on a narrow screen.
Keep the chosen arrangement inside the card even when its outer width grows.

| Choice | Desktop tracks | Information to show |
| --- | ---: | --- |
| x1 | 1 or 2 | Compact priorities, pings, services and speed test. Keep both rates visible during a run. |
| x2 | 1 | Identity and value. Omit history and decorative icons if space runs out. |
| x4 | 2 | Identity, value and short status. Wrap long addresses. |
| x8 | 4 | Group related values and show available history. |
| x12 | 6 | Separate the measurements into labelled groups when space permits. |
| x16 | 8 | Extend graphs and distribute groups across the row. |

In compact priorities, keep the order number, link name and health indicator.
Hover over or tap the indicator to see the address with the usual privacy
masking. Keep selection and reordering on the rest of the card.

Use the content to determine height. Align adjacent cards to their grid
cells. Editing previews the actual layout with the same breakpoints.
Preserve focus and existing actions when the user changes width.

Align ping readings, service status and addresses under the name. Crop
the large background icon at the left edge, keeping the lettering clear.
Outside the short row, pair adjacent x1 checks in display order,
top to bottom. Allocate one column per pair when fitting the grid.
Keep each destination independently editable and preserve enough height
for wrapped labels and service controls.

### Available sizes

The table describes the main layout. Use x1, x2, x4 and x8 for network
controls when editing the separate phone layout. Keep a previously
saved extra size available until the user chooses a new one. The
layout reader still accepts earlier widths. When a widget fills an
incomplete row, its chosen size controls type, spacing and chart scale.

| Widget | Sizes | Use of additional space |
| --- | --- | --- |
| Priorities | x1, x2, x4, x8, x16 | At 490 px of usable width, lay out the existing connections in columns of at least 230 px. Retain the same order, drop slots and selection rules. |
| Ping | x1, x2, x4, x8, x16 | Keep the current latency visible. At half or full size, draw the recent successful samples when space permits. From 490 px show their minimum, mean and maximum. |
| Service | x1, x2, x4, x8 | Put status and address below the name on narrow cards. Keep the existing profile selector and panel action. |
| Speed test | x1, x2, x4, x8, x12, x16 | See the example below. |
| Internet quality | x4, x8, x16 | Compare missed checks, jitter and latency during a speed test for each ping target on the current uplink. |
| Cell changes | x4, x8, x16 | Show the time, bands, PCI and SINR change for each primary cell transition and the observed link interruptions. |
| GPS | x2, x4, x8, x16 | Show cached fix status, satellites and age. From x8, reuse the GPS page’s raster style when maps are enabled. Vector styles offer an explicit OpenStreetMap fallback. |
| Second modem | x16 | Reuse the read-only modem header for the first other device. Omit private contact and addressing fields. |
| All modems | x4, x8, x16 | Choose bars, segments, rings or numbers. Compare both rates against a shared peak. Highlight the selected modem. Arrange two devices side by side from 376 px of usable width. Stack them on narrow screens. Show model, operator, radio generation, status, RSRP, SINR and both transfer rates. |
| Watchdog and dialer | x4, x8, x16 | Keep the current status above the last action, reason and observed recovery count. Wrap the details into columns as space allows. |
| Signal and temperature | x2, x4, x8, x16 | At x2 fill the space below the reading with a vertical meter. In Numbers mode centre the unit below the larger value. Add a trend from x4 and a summary from x8. Use only samples for the selected device. |
| SIM traffic limit | x2, x4, x8 | Show usage and billing period progress. Link to the Statistics page for configuration. |
| Current speed | x2, x4, x8, x16 | Share the range between directions. Show green download and blue upload arrows. |
| Traffic | x2, x4, x8, x16 | Show totals in both directions. Each graph represents rates derived from adjacent counter samples. From 300 px arrange directions side by side. |
| Connection time | x2, x4, x8, x16 | Use a compact timer. At half or full size with at least 300 px, separate days, hours, minutes and seconds. |
| Smart stack | x2, x4, x8, x16 | At x2 show one reading on the current page. At x4 show up to three. Expand to see every reading. Swipe or use the arrow buttons for signal, carriers, temperatures, session and recent events. Optional rotation advances on a visible poll after ten seconds. |
| Compare readings | x2, x4, x8, x16 | At x2 show one series and a count of the others. At x4 show the shared plot with up to three labelled values. Expand for the full chart. Use a shared time axis and scale for carrier or antenna RSRP, traffic rates or pings. Fixed scales use −140 to −40 dBm, 0 to 100 Mbps or 0 to 200 ms. The legend retains the measured value. |
| Antennas | x2, x4, x8, x16 | Keep antenna selection and receive diversity with the receiver readings. Use vertical meters at every size. On x2 put extra branch measurements behind a disclosure. |
| Cell information | x2, x4, x8, x16 | Show the selected carrier, band and width. At x4 add available channel and PCI with the existing visibility and privacy rules. |
| Neighbour cells | x2, x4, x8, x16 | Show the count and strongest RSRP. Add band names at x4. Keep locking in the full table. |
| Compare LTE cells | x2, x4, x8, x16 | Show selected and available targets, progress and the running stop action. Add target details at x4. |
| Frequency management | x2, x4, x8, x16 | Show the selection count and generations. Add individual counts at x4. |
| Restart modem | x2, x4, x8, x16 | At x2 show a shortcut and at x4 list available restart methods. At x8 put icons above labels. At x16 place them beside labels. |
| TTL | x2, x4, x8, x16 | Show incoming and outgoing overrides for IPv4 and IPv6. Empty fields use the system default. Keep TTL on OpenWrt only. |
| Carriers | x2, x4, x8, x16 | Count active carriers only. Show band names and RSRP. Add total bandwidth and a second signal reading at x4. Expand for all carriers and controls. |
| History and signal chart | x2, x4, x8, x16 | Show the selected carrier and current value. At x4 add the recent trend. Preserve independent carrier and metric selections. |

### Cell and modem controls

At x2 and x4 a summary opens the original control in a full row.
Close returns the card to its requested size. This temporary expansion
does not save a layout, submit a command, discard a draft or recreate a
control. The editor keeps these previews inert. On phones the size handle sits
inside each preview so the gap between rows remains 10 px.

* Move cell information as one group. Fields controls visibility inside that
  group. The optional six-digit mask after `-m` uses the stable order in
  `cellKeys`. A set bit hides a field. Switching PCC/SCC changes only this
  group. A missing carrier falls back to PCC.
* Put All and the available generations in one filter, in ascending order.
  Filters affect visibility only. Select all edits one generation's draft,
  including when filtered. Keep Cancel, Apply, warnings, access checks and
  separate SA and NSA masks. Reset restrictions invokes the existing All
  bands action immediately. Classic keeps its original label.
* Keep the selected cells, mode and active stop action in view. Options
  exposes the remaining controls, including rollback. Checked options stay
  visible. Each result groups its actual serving cell with its measurements.
* The TTL and restart tiles use the existing inputs and commands. An empty
  TTL input disables the override. Keep the device defaults as placeholders.

## Shared appearance

Use the variables at the top of `page-design.css`. Change them there when
adjusting a whole group of widgets.

In Customize, open the editor on the modem summary itself. Use the same
popover and mobile controls as other widgets. The summary stays fixed and
shares its appearance across every page of the New layout. In Vivid mode
use light green and blue readings and solid SIM buttons with a distinct
selected state. Keep the theme's borders, spacing and text styles.

For priorities, each ping, each service and the speed test, Auto follows
the shared card background preference. A widget can instead store its
own choice at the end of its layout entry. Use `-b0` for no background,
`-b1` for numbers and `-b2` for icons. Number uplinks in priority order
and other network widgets in visible order. Use the same blurred speedometer for all
speed test providers. Crop the left third of the icon at the card edge.
During a test, animate the background needle near the end of the dial
and pulse the active uplink icon. These effects indicate a running test.
The numeric rates show actual throughput. Keep numbered backgrounds
static and respect the system preference for reduced motion.
Keep the provider name and stop control in the foreground.

Choose the network colour or a fixed palette, background intensity and
visible readings. These preferences belong to the shared appearance record.
The optional palette and three hexadecimal digits encode the hidden fields
in `summaryFields` order. Preserve this suffix when changing meter style.
When saving both appearance and layout, check both revisions before writing
either. Appearance-only edits leave automatic layouts intact.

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

## Passive modem and connection widgets

Add these cards from the gallery in simple or Pro mode. Existing layouts
keep their current contents. The cards share a read of published data on
the normal dashboard tick, at most once every five seconds while visible.
No card starts a modem poll, a network check or a background job.

- Keep ten minutes of completed checks per destination and uplink. Jitter
  is the mean absolute difference between consecutive successful checks
  within 30 seconds. Only count probes made during actual transfer in
  the most recent observed test for the loaded average.
- Compare consecutive primary cell samples up to a minute apart. Never
  infer an outage from silence. Use the interface event log for outages.
- Read GPS only from a matching receiver snapshot less than ten minutes
  old. Label positions older than 30 seconds as the last fix. Omit
  coordinates in compact, private and editing views. Never turn GPS on.
- Use the selected tab's own readings for the highlighted device. The
  selected modem can differ from the active Internet route. Match watchdog
  state by device path, USB generation when present and interface.
- Show the age of other devices' snapshots. Discard readings after 90 seconds
  on OpenWrt and 30 seconds in Web. A device without a snapshot keeps a
  placeholder. Derive transfer rates from two recent samples belonging to
  the same device. Leave missing rates blank after a counter reset.
- Show a dial in progress only when the connection owner reports it.
  A retry countdown indicates the next check. A successful check, a manual
  stop or an available backup can change what happens next.
- Count observed returns from down or gone to up, full or limited on the
  selected interface during the last 24 hours. Manual stops, gaps and changes
  of preferred route alone do not count. The in-memory link history holds
  up to 64 transitions across all interfaces. Use ≥ for a known lower bound
  and a dash when the history is unavailable. If the owner no longer
  reports a recovery action, show the last observed return to service.

## Groups, history and saved sets

- The gallery previews available widgets in the draft. A group has two or
  four distinct fields. Row, Grid and Focus share one plot. Selecting a
  field changes the plot. A carrier selection applies to radio fields only.
- Keep field codes stable. Codes a through k represent RSRP, SINR, RSRQ,
  RSSI, temperature, CSQ, download, upload, first ping, RSCP and Ec/Io.
  The prefix selects row (r), grid (g) or focus (f). A pair uses r.
- The connection timeline aligns the uplink, carriers, primary RSRP,
  download rate and a selected ping target on a ten-minute time axis.
  Read the existing link transitions and completed checks once on entry
  and on resume. Convert host uptime to page time. Keep gaps, skip stale
  replies and count each cached result once. Each ping cell spans 30
  seconds. A missed reply takes precedence over a later success within
  that interval. No measurement is a separate state.
- Only a saved layout containing Ping history or Connection timeline
  enables background checks for configured automatic ping targets.
  Sessionwatch on OpenWrt and the Web server reuse the existing probe
  cache and skip recent UI requests. Run at most three checks per pass,
  no more often than every 30 seconds per target. Manual probes stay
  manual. Keep the last ten minutes in RAM, up to 420 results per host
  system. No per-modem or per-tab workers are needed.
- In Auto mode, compound radio widgets use the shared meter preference.
  Tables retain their numeric labels. Use small rings beside them, and
  retain the larger dials for individual readings. A per-widget override
  always takes precedence. Leave plots, timelines and action progress
  independent of the meter preference.
- The antenna range uses actual sample timestamps. Reading the same
  cached value twice must never extend its lifetime.
- The status stack prioritizes thermal warnings, connectivity issues and
  SIM quota alerts. Manual selection temporarily takes precedence.
- Each mode has four named slots on the host. A snapshot saves a copy of
  the draft. Preview and Undo affect the editor only. Apply changes to the
  active layout with Save. Keep a revision even for deleted slots.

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
