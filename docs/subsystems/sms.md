# SMS: reading, sending, storage, archive

Every SMS operation in the app goes through one script, `root/usr/share/5gmodem/smsbridge.sh`. It picks the transport for the target modem: `sms_tool` on an AT port, the `sms_tool_mm` wrapper over `mmcli` for modems owned by ModemManager, or `hilink.sh` (HTTP API) for HiLink sticks that have no AT port. Whatever the transport, the output is in `sms_tool -j` format, so the pages (`sms.js`, `smssettings.js`, the status include `10_5gmodem_sms_info.js`), the notifier (`tgnotify.sh`) and SMS commands (`smscmd.sh`) never need to know which one was used. The bridge also owns the read/unread memory, the outgoing queue, the router-side archive, and the slot purge. Its own PDU encoder, `smspdu.sh`, handles text that GSM-7 cannot carry.

Related docs: [notifications.md](notifications.md) (Telegram/ntfy/webhook, SMS commands, LED, cron), [ussd.md](ussd.md).

## TD Tech MT5700 SMS

The `3466:3301` path is selected from the send port's own USB ancestry, not the globally active modem. It uses the existing UCS2/concatenated PDU encoder, but submits each part as `AT+CMGS=<length>` followed by a literal backslash and `r`, then the PDU, in one AT command. This follows the reference implementation's documented hardware behavior: no input prompt or Ctrl-Z is needed. `AT+CMGF=0` must succeed first; only `+CMGS: <reference>` confirms submission. An `OK` without a message reference is insufficient.

There is no immediate generic-send fallback on this modem. A timed-out submission may have reached the network, and restarting a multipart send after some parts were accepted duplicates those parts. Such results return code 4 and do not enter the outgoing retry queue. If an already queued message encounters this result, its entry is retained as `.unknown` and excluded from automatic retry; `queue-list` exposes `state=unknown`. Inspect delivery before resubmitting it.

Reading and storage continue through `sms_tool` and the existing three-memory `CPMS` handling. Batch deletions run from the highest slot down because MT5700 may compact indices after deletion. This is verified with local behavior checks, not a live SIM; receive decoding, actual SMS delivery and SIM/ME persistence still require the field test. IMS/CEUS provisioning from the reference's specialized settings screen is not applied automatically.

## smsbridge.sh verbs

| Verb | Purpose |
|---|---|
| `recv`, `sent`, `status [store] [port]` | inbox / sent list (JSON), storage line |
| `dump [store] [port]` | inbox as plain text (for "save to file") |
| `delete <index\|all> [store] [port]` | synchronous delete |
| `delete-start <i,j,...>` / `delete-run` / `delete-status` | background bulk delete with progress in `/tmp/5gmodem/smsdel_<path>.json` |
| `send <number> <text> [port]` | send, falling back to the queue |
| `queue-run`, `queue-list` | resend one queued message per round / list the queue |
| `seen`, `seen-add <key>...`, `seen-reset` | read/unread memory |
| `tg-add`, `list-add <channel> <key>...` | per-channel "delivered" lists (tg, ntfy, hook) |
| `unseen <lists> [store] [port]` | unread messages for the given lists (used by the notifier) |
| `newdump`, `newcount [for=<path>]` | unread mirror for external programs and the envelope badge |
| `markread` | HiLink only: mark read on the stick |
| `fwdhead` | header line for forwarded messages |
| `archive-run`, `archive-why` | archive merge plus slot purge / purge diagnostics |

The target modem is `SMS_MODEM=<usb path>`. When it is not set, the active modem is used. The notifier and SMS commands go through every modem in `registry.sh paths` this way. Before that change, a router with a Compal and a Telit never forwarded the Telit's messages (2026-08-01).

`dump` exists so that the browser no longer needs `exec` permission on `/usr/bin/sms_tool` in the ACL, which used to let any arguments through from the page. `smssettings.js` and the status include also call the bridge instead of the binary for the same reason. One side effect: the string `'2>/dev/null'` used to be passed to `sms_tool` as a literal argument, because `fs.exec` is not a shell.

## Transport selection

- `_via_mm` decides. It requires `5gmodem.sms.sms_via_mm=1`, an executable `sms_tool_mm`, and `_active_is_mm` for the target modem. The flag is global, but the transport belongs to each modem. When the flag was set for a Compal, switching the active modem to a Telit sent the Telit's SMS through `mmcli` as well, and the list came back empty. So the flag now only means "the MM path is allowed". The protocol of the target modem's interface decides:
  - `modemmanager` always uses MM;
  - proxy protocols (`mbimp` and the like, `proto_in proxy`) use MM only while `_mm_ready` says MM has the modem in an `enabled`..`connected` state. The answer is cached for 15 s in `/tmp/5gmodem/smsmm_*`, and a change is logged.
- Deciding by protocol alone failed on hardware. On a Compal RXM-G1, sending through ModemManager fails inside the firmware (`MobileEquipment.PhoneFailure: MBIM status error: Couldn't send SMS part`), while `sms_tool` on the same modem's AT port works. The global zero in the config was correct for that hardware, so the flag stays decisive.
- `_port_is_mm` (used for sending) asks `registry.sh port` for the port's owner, and also requires `mmcli -L` to list a modem. While the bridge itself inhibits the modem, the port is free and plain AT is the right path.
- HiLink branch: used when `kind=hilink` and either web metrics are on or the modem has no AT character device. The AT port is read from the target modem's own section, not the global key: the global key describes the active modem, so a neighbouring stick would otherwise use someone else's port. `hilink.sh` always gets the path. Without it, delete, send and the counter all went to the active modem's SIM (audit 2026-09-12).
- When there is no port at all, the bridge returns `[]` rather than an error, so the page shows "no messages" instead of a red message about a missing `/dev` node.

## Port lock and timeouts

- Reads take `at_lock` (atlock.sh) with a 15 s timeout. Before this, reads running in parallel with metric polling came back truncated, and other commands' answers ended up in the message text. If the lock times out, a read goes ahead anyway: losing messages is worse than the risk of mixed output.
- `at_lock` sets nothing on failure (`_AT_LOCK_HELD` stays empty), so "did we get the lock" is taken from its return code (`_AT_LOCKED`). Testing the variable meant the send guard never fired (audit 2026-09-12).
- `_sms_run <timeout> cmd...` runs `sms_tool` in the background with a watchdog, because `sms_tool` has no timeout of its own. The parent polls only until timeout plus one second; a surviving child receives KILL and returns timeout status 124 without an unbounded wait. Child output is buffered in a private temporary file so a stuck child cannot retain the command-substitution pipe, and normal output/exit codes are preserved. The child and timer close descriptors 7/8/9. Sending TERM followed by an unconditional wait is insufficient when a worker cannot exit, as seen on an FM350 in the field. An L850/XMM silently hangs on `delete all` (2026-07-31). Every SMS operation after it queued forever, and the page spun "Loading messages" endlessly. For FM350 interface 06, surviving workers can also schedule the restricted serial recovery. The watchdog closes the port fds (`8>&- 9>&-`), like `at_query`. If another process holds the port in a long operation (`at_long_busy`), the call returns early.
- `queue-run` with an empty queue exits before the lock, and before sourcing `lib.sh`. It runs every `sessionwatch` round, and its idle waits of up to 15 s piled up with the real readers until they choked the SMS page (2026-08-10).
- `status` while the port is busy returns the last good answer from `/tmp/5gmodem/smsstatus_<port>`. A counter has nothing to lose. One more waiter on a hung port also used the short `-s ME` form, which moves FM350 reception to the SIM (see below). Field report from 2026-09-14 (FM350-GL, app 2.5.1): `sms_tool -s ME status` stuck in D state on ttyUSB3, and the metrics port busy for eight minutes.

## Storage (CPMS)

- `sms_tool -s XX` sends the short form `AT+CPMS="XX"`. In answer, the FM350-GL resets mem2/mem3 to the factory `SM`: `ME|ME|ME` became `ME|SM|SM`, checked on a live modem on 2026-08-31. Every opening of the SMS page therefore moved reception back to the SIM while we read modem memory, and the user saw an empty list with an SMS already delivered.
- So `_store_pick` applies the full three-slot form (`sms_apply_cpms`, lib.sh) and calls `sms_tool` without `-s`, because it reads the current mem1 anyway. The short form is used only when the full form could not be applied. `smstool_led.sh: store_arg` does the same, since the LED watchdog runs in a loop and would otherwise break reception again and again.
- The storage is set again once per boot, under the port lock, for the active modem only. The `storage` key is global, and the bot walking neighbouring modems would otherwise overwrite it with their values. There are two reasons for this. First, many modems lose `+CPMS` after their own reset, and `set_sms_storage` only runs from resolve/autosetup, so mem3 goes back to the factory value in between. Second, version 2.4.38 wrote an unreachable storage into the config for some users (complaint of 2026-08-30). Both this one-time setup and the per-request storage pick skip the port while a `modemmanager`-proto modem is not yet exported by MM (`mm_assembling`): AT on its ports during MM probing was part of the boot race in issue #61. Since 3.9.16 the check lives in `sms_apply_cpms` itself, so every caller (modem switch, settings, the LED helper) waits as well, and it also counts an enabled MM service that has not started yet. In #61 the storage was applied before the MM process existed. The marker `/tmp/5gmodem/cpms_<port>` is set only on success, with at most three failed attempts, because a silent modem would cost an AT timeout on every bot round. If the value was corrected to match reality, the corrected one is used.
- `sms.storage_touched=1` (written by `smssettings.js` only when the user changes the value) makes `set_sms_storage` in `msw/iface.sh` keep the user's choice. Without it, the choice would be overwritten on every modem switch.
- For AT modems, `AT+CPMS=?` can confirm that the SIM is the only supported receive storage (`mem3`) and that it can also be read (`mem1`). The inbox and router archive then use SIM storage for that device while keeping the configured preference for other modems. A USB FM350 may also be identified by a successful modem-memory write whose readback still shows `mem3=SM`. Inconclusive probes leave the normal storage selection available.

## Reading

### Status line format

`status` prints `Storage type: XX, used: N, total: M`, the `sms_tool` format. Older code took the count as `substring(17, indexOf("total"))`, and `Storage type: MT,` is exactly 17 characters, so every producer (the bridge with the archive on, `sms_tool_mm`, HiLink) prints a two-letter label. `sms.js: sms_parse_status` now uses a regex. The positional parse broke on any format deviation, `u` came back empty, and the list silently stopped redrawing because rendering was guarded by `if (u)`.

With the archive on, `status` counts the archive rather than the modem. When the purge is active the modem is nearly always empty, so "used: 0 of 10" would be true for the hardware and false for the inbox the user actually reads.

### Timezone

`sms_tool` prints SMS time in UTC and ignores `$TZ` (on a live port, `TZ=MSK-3` and `TZ=UTC0` both give `+0000`). The browser converts to local time (`sms.js: sms_localtime`), since it knows the user's zone. Messages displayed three hours off before this. The bridge adds a `tz` field when it knows better:
- `_pdu_tz` reads the raw PDU (`sms_tool -r`), takes the timezone from the SCTS (quarter-hours, sign bit) and caches it per port in `/tmp/5gmodem/smstz_<port>`, keyed by a signature of indices and timestamps. It is skipped for MM.
- `sms_tool_mm` emits `tz: local`, because `mmcli` timestamps are already local.
- The archive stores the tz in the record header.

The notifier and SMS commands compare ages in UTC for the same reason.

### Encoding fixes

- `utf8_fix` (lib.sh) runs once, at the bridge output. `sms_tool` prints U+00A0 and guillemets as single latin1 bytes. This used to be fixed only in the bot, so the Inbox page showed replacement diamonds. The bridge is the only way in to messages for every consumer, so the fix lives there. It is idempotent: valid UTF-8 passes through unchanged.
- `sms_tool` 2025.08.x `-j` sign-extends code points whose low byte is >= 0x80 and prints `ÿffffa0`-style escapes. `sms.js` rewrites `\uHHffffffLL` to `\uHHLL` before `JSON.parse`. The real fix belongs in the `sms_tool` JSON escaper.
- `sms_tool` escapes `\n` but not `\r`. On an MV31-W the sender arrives as `beeline\r`, and a raw CR is illegal in JSON, so `JSON.parse` threw and the page showed "no messages" with a counter of 3/3 (2026-08-10). Over SSH the same JSON looked fine, because `jsonfilter` is lenient. The page replaces raw control characters with spaces and trims the result. The archive strips CR from the sender for the same reason (see below).
- The `sms_tool` UCS2 decoder replaces U+0080..U+00FF with U+FFFD. Operators use those code points mostly as spaces, so the page turns U+FFFD into a space.
- The bridge escapes JSON with `sed`, not awk `gsub` (`_nd_jesc`, `seen`). In busybox awk the `gsub` replacement `"\\\\"` produced one backslash and `"\\\""` a bare quote, so the function failed to escape exactly the characters it was written for. A sender name containing a quote or backslash broke the whole `seen` JSON, and the page and bot then got an empty seen list and resent everything every round (audit 2026-09-12).

### Multipart messages

- Parts are stored and returned as they are, with `part`, `total` and `reference`. Consumers merge them: `sms.js` (`sms_merge_parts`) and the key builder `_kb_build` in the bridge. `tgnotify.sh` and `smscmd.sh` do not group on their own: the bot reads the bridge's groups (`unseen`), and SMS commands group parts by the bridge's key from the `keys` array.
- The merge groups by UDH reference plus sender and total, not by timestamp alone: parts of one message differ by seconds. Parts are ordered by part number, not by storage index.
- The reference is 8-bit, so one sender reuses it. Grouping by reference alone let a months-old message hide a new one with the same reference (or glue their parts together), and the old one could not be deleted from the page. Two extra rules apply in both the page and the bridge: a part joins a group only within 24 h of the group's first part (`KB_WINDOW` / `SMS_GROUP_WINDOW`), and only into a free part number. A part whose number is already taken by a different text starts a new group. Parts carry the SMSC time stamp, so the parts of one message are seconds apart however late they are delivered; 256 long messages from one sender within a day do not happen. When a time cannot be parsed, the window is not applied.
- One part number means one segment. A segment can be stored twice when the operator resends a lost part, and both copies stay on the SIM with different times. On 2026-09-06 (ref=8) part 1/4 arrived at 15:09 and the full set at 15:10, so the start of the message was shown twice. A byte-identical copy joins the group: the later copy gives the time, because it belongs to the set that arrived complete, and the earlier copy's index stays in the card's `data-index`. Deleting the card frees both slots; before, the dropped copy survived the delete and came back as a stray `[1/4]` card.
- If fewer parts exist than declared, the page shows a notice. On a full SIM the tail of a long message simply does not fit (seen: 3 of 5 parts at 15/15), and a silent fragment looks like our bug.
- `mergesms` handling: an unset value rendered nothing, because neither branch ran, so the page now normalizes it with "1" as the default. The shipped config has `mergesms='0'`, so the page turns merging on automatically when it sees `total > 1`. It records `mergesms_auto` so that a later opt-out by the user is respected.

## Read/unread memory

- A modem cannot be asked whether a message was read. `sms_tool -j` does not return the status, and `AT+CMGL="ALL"` reports `REC UNREAD` only until the first read, after which the modem marks everything `REC READ`. So the app tracks this itself, and the router keeps the memory. `localStorage` would be different in every browser (a phone would not know what was read on a laptop) and is lost when the cache is cleared. The bot uses the same memory, which is why it does not resend after a reboot.
- Files: `/etc/5gmodem/sms_seen.<path>` for the page, and `sms_tg.<path>`, `sms_ntfy.<path>`, `sms_hook.<path>` for each forwarding channel. `sms_tg` is copied from `sms_seen` once (marker `sms_tg_migrated`). The files are kept per USB path, not per SIM: the app does not store the ICCID, and asking the modem for it on every mark would mean an AT round-trip in the shared queue. The cost of a miss is mild, because after a SIM swap some messages light up as new once. Each list is trimmed to `SEEN_MAX` (500) plus `archive_limit` lines.
- Keys are built in the bridge (`_kb_build`) and returned in a `keys` array next to `msg`. A single message gets `sender|time|hash16(sender|time|text)`. A multipart group gets the time of its first part plus a hash of the joined text. The legacy key `sender|time` is still accepted (`_kb_known` checks the old form for every member of a group), so lists written by older versions stay valid.
- The storage index is never part of a key, because the modem reuses freed indices and a new message would inherit an old mark. The part number is not part of a key either: the page has merged and split views, so a key that included it would change on toggle and flash the whole inbox as new.
- A merged card carries all its part keys (`data-keys`), including dropped duplicates, and marking it marks all of them. Parts of one message can carry different times (the SMSC stamps each segment, and a resent segment arrives a minute later). When only the first part was marked, the envelope badge never cleared, because `newcount` counts per part (2026-09-06, the T-Mobile ref=8 case above). A card counts as unread if any part is unmarked.
- The seen file belongs to the modem whose list is on screen. The arrows on the page change only `sms.readport`, so marking a neighbour's messages wrote its keys into the active modem's file. The neighbour's badge never cleared, and the foreign keys could hide a future message from the same sender in the same minute (audit 2026-09-12). The page resolves the path from the port via `listmodems.sh` and, if it differs from the active modem, calls the bridge through `fs.exec` with `SMS_MODEM` set.
- First run (no file yet): `seen` returns `{"first":1}`. The page records the current messages as seen and draws no badges, since they may have arrived a year ago. `newdump` does the same for a modem it meets for the first time, writing the file directly because keys contain spaces and would split as `seen-add` arguments. With the bot enabled, `tgnotify` runs before `newdump` in the loop and has already created the file.
- `newdump` writes the unread mirror `/tmp/5gmodem/sms_new.json` once per `sessionwatch` round, for every modem. `newcount` reads the mirror, which is cheap and needs no AT, so the page can poll it on every tick. On an Android phone `newcount` asks the phone over adb instead; that answer is cached for `NC_TTL` (10 s) per modem in `/tmp/5gmodem/smsnc_<path>`, and `markread`, `seen-add`, `seen-reset` and deletes drop it. The mirror path is not cached, since it costs no port access. Because the page writes `seen` instantly but the mirror updates only once a round, `newcount` subtracts each modem's seen file. It does this for the total across all modems too, otherwise the total overcounts.
- One SIM read per `sessionwatch` round: the bot (`unseen`), SMS commands (`recv` with `SMS_BG=1`) and the archive (`archive-run`) used to run three full `AT+CMGL` reads in a row every 30 s, seconds each on a full SIM, while metric polling waited. Background readers now share one read for `_LIVE_TTL` (20 s) in `/tmp/5gmodem/smslive_<port>_<storage>`; `archive-run` without arguments reads the configured storage like the others. Pages always read live and refresh the shared copy. Every delete (page, purge, forward-delete) drops it, so a cached index never points at a freed slot.
- Devices without an SMS channel (no tty, no cdc-wdm, not HiLink; a tethered phone, for example) are skipped before reading. With an empty port, the bridge falls back to the global `readport`, and the active modem's inbox would show up again under the phone's name. Modems with background AT disabled by their owner (`bg_at_off`) are skipped too.

## Sending

### Transport per port

`_send_one <port> <number> <text> [fast|slow]`:

- **The port belongs to MM** (`_port_is_mm`, or a proxy proto with MM ready): send through `sms_tool_mm`, since MM keeps the port open and reads every answer, and it encodes UCS2 itself. If MM fails, the AT path is tried, because it sometimes wins the read race. Cyrillic needs our own PDU there too: `sms_tool` would send `?????`.
- **The port is ours**: our PDU path (`_send_pdu`) is primary for all text, and `sms_tool` is the fallback only for GSM-7 text. `sms_tool send` does not wait for the `>` prompt after `AT+CMGS`. It sleeps exactly 1 s, sends the body, then waits only 5 s for `+CMGS:`. Modems that are slower than that answer `No response from modem`. On an EP06-E the direct PDU dialog succeeded when the tool did not. Skip the fallback on a busy port, a failed mode or prompt handshake, an ambiguous submission, or a storage-only CMGW operation. UCS2 also encodes Latin text correctly, with a slightly shorter part limit.
- **Time budget**: the page uses fast mode (MM 20 s, AT 15 s), the background queue slow mode (60/45 s). Through MM, a Compal in MBIM took 6 s for one run of a command and 88 s for the next. It is better to say "queued" quickly and finish in the background.
- **Lock**: `send` requires the port lock. Writing over another exchange loses the `>` prompt and leaves garbage on the port. Without the lock the message goes to the queue.

### Encoding limit of sms_tool

`sms_tool` works in PDU mode and picks GSM-7 for Cyrillic, so the recipient gets `?????`. This reproduces with the tool alone, without the app, and `-c 2` has no effect on `send` (it applies to USSD). Non-GSM-7 text is therefore always sent as our own UCS2 PDU (`smspdu.sh`).

### Number normalization

`_norm_num` brings the number to international format once, for every transport. The page passes the number as typed or as stored in the phonebook, and the `+` gets lost. Two failures looked like "SMS does not go out":
- ModemManager on a QMI modem (Compal): `Unhandled QMI protocol error (54): Couldn't write SMS part ... WmsCauseCode`;
- our PDU marked the number as national (TOA 0x81) and the SMSC answered `+CMS ERROR` (Telit).

Rules: a leading `+` is kept. A leading `00` becomes `+` only if at least 9 digits follow, because service numbers such as `000100` also start with `00` and the network rejects `+0100`. 11 or more digits not starting with the trunk prefix `8` or `0` are treated as international without the `+`. Short numbers (900, 0500) and national `8XXXXXXXXXX` are left alone. `smspdu.sh: _num_pdu` applies the same TOA rules. Queue entries written before normalization existed are normalized when they are sent.

### PDU send dialog

`_send_pdu <port> <number> <text>`:
- `AT+CMGS=<len>` is answered with a `>` prompt, and only then does the modem accept the PDU terminated by Ctrl-Z. `sms_tool at` cannot hold such a dialog.
- Keep the port open and locked throughout the dialog. Wait up to 5 seconds for `OK` after `AT+CMGF=0`, then up to 8 seconds for the prompt following `AT+CMGS=<len>`. BusyBox ash reads the prompt one byte at a time because the modem can omit the newline. Ignore echoes and unrelated notifications. Write the PDU and Ctrl-Z only after the prompt.
- Allow 25 seconds for a numeric `+CMGS:` reference. This is a local wait budget. A modem may respond later. After Ctrl-Z, silence or an unrecognized reply is an unknown result. Do not retry automatically. An explicit error on a later part of a multipart SMS also leaves the overall result unknown.
- Write ESC to cancel pending input on failure. Log the port, stage, length and error category or numeric code. On an explicit error, extract only a bounded `+CEER:` line from the extended error query. Keep command echoes, recipient and PDU out of the system log. Extended error information can describe an earlier network event.
- ModemManager ownership blocks direct submission. Keep the dedicated TD Tech transport separate.
- When the Olax F90 profile selects AT storage and `AT+CNMI?` reports `mt=2`, `_cnmi_fix` switches to `AT+CNMI=3,1,0,1,0` so incoming SMS are saved to `SM`.
- `SMS_PDU_CMD=CMGW` swaps the verb to write-to-memory, which tests the encoder without actually sending (and without cost).

### Success line

Only the code that actually sent the message prints the success line. `sms_tool` and `sms_tool_mm` print `sms sent sucessfully: N`, with `sms_tool`'s typo, while our PDU path and `hilink.sh` web-API senders are silent on success. The `send` branch prints `sms sent sucessfully` when the HiLink path succeeds or when no `*sucessfully*` line came back from AT/MM, and exits non-zero on web-API failure (`{"success":false...}` or `{"error":...}`). Otherwise the page showed two lines or masked send errors. `sms_tool_mm` keeps the typo on purpose, because callers match it.

### Outgoing queue

- The AT port is shared by metric polling, inbox reads, SMS and USSD. If the user pressed Send while the modem was receiving a two-part message, the `>` prompt came late: the user saw `sms sending failed` and the message was lost. Failed or blocked sends now go to `/etc/5gmodem/smsq/<time>.<pid>.sms`, and `queue-run` (from `sessionwatch`) sends one message per round, because the port is also needed for metrics.
- The queue lives on flash, not in `/tmp`: an unsent message must survive a reboot. Entries are few and tiny, so flash wear does not matter.
- File format: `to=`, `port=`, `tries=`, `born=`, a `text:` line, then the body with no trailing newline. The read loop needs `|| [ -n "$line" ]`, because `read` does not return a final line without a newline. Without it the body was read as empty, the entry was treated as corrupt, and the message was deleted silently (caught on the first queue run).
- Limits: 10 tries or 24 h, after which the entry is dropped with a log line.
- `send_inhibit_mm=1` (off by default) is a last resort, used in the background queue only. It runs `mmcli --inhibit-device`, waits up to 15 s for MM to release the modem, sends through our PDU, then releases it. On a Compal RXM-G1 in MBIM with weak signal (RSRP -114, SINR -5), sending through MM randomly worked, failed with `Couldn't send SMS part: Failure`, or hung. With MM inhibited, the same message went out by PDU in 4 s. The cost is high: MM picks the modem up again slowly, and the interface was down for about a minute on the test stand.

## sms_tool_mm (ModemManager wrapper)

- This is an `sms_tool`-compatible wrapper over `mmcli` for MBIM/QMI modems under ModemManager, for example the Compal RXM-G1 ("Tri Cascade Inc. VOS_5G", 05c6:90d6). MM captures incoming SMS, so the AT storages (`+CMGL`) stay empty, and sending over AT is unreliable on those firmwares. It supports `recv`/`status`/`send`/`delete` and the flags `-s/-d/-f/-j`; port and storage are ignored.
- Modem index: `mmcli -m any` fails silently when MM has two modems. With a pair of T99W175 (2026-07-30), "any" hit the modem without a SIM: the list was empty and sends went nowhere, with no error anywhere. The index now comes from `modemswitch.sh mmindex [MM_MODEM_PATH]`, and `any` is only the fallback. When the bridge purges or deletes, it passes `MM_MODEM_PATH`, because otherwise the delete would go to the active modem.
- Stale partial messages: over MBIM, MM sometimes fails to assemble a multipart SMS (operator messages with an alphanumeric sender). The object stays in `receiving` forever and blocks reception of every later message, which are then lost. Deleting the stub unblocks reception (verified on hardware). A healthy multipart assembles in seconds, so anything stuck in `receiving` for more than `STALE_RX_SECS` (120 s) is deleted. The age is measured from when we first saw it stuck (uptime marks in `/tmp/5gmodem/smsrx/<mm index>`), not from the message timestamp. Messages handed over from storage after a reboot carry the sender's hours-old or days-old time and were deleted the moment they passed through `receiving`.
- `mmcli` uses `key='value'` syntax, which breaks on a single quote in the text, so the wrapper replaces `'` with U+2019.
- After sending, the MM object is deleted (sms_tool keeps no sent messages). On failure it is deleted too, so drafts do not pile up.
- `mmcli -s` answers are cached per MM pid in `/tmp/5gmodem/mmsms/` for messages already in state `received`.

## Router-side archive

### Why

- **ModemManager path**: on a Compal RXM-G1 in MBIM, incoming messages exist only in MM's RAM. With an unread message present, all three AT storages report `used: 0`, and after MM recreates the modem object it logs `couldn't load SMS parts from storage 'mt': No SMS PDUs read`. MM recreates the object routinely: our own recovery in `mm-inhibit.sh` (unbind/bind), our send-time inhibit, a USB flap, an MM restart, a reboot. On 2026-08-02 a message survived ten idle minutes and vanished exactly at an unbind/bind, together with the change from Modem/3 to Modem/4. So for the MM path the archive is always on.
- **AT modems**: modem memory is tiny, and some modems have none. The FM350 answers `AT+CPMS=?` with `("SM"),("SM"),("SM")`, which means SIM only, with ten slots. After ten messages the operator stops delivering until someone empties the inbox. New installs ship with the archive on (`sms.archive=1` with `archive_purge=1` in the default `/etc/config/5gmodem`); existing configs keep their value, and a config without the option counts as off. Modem storage cannot be trusted to report its own size: a field report showed a built-in module answering `AT+CPMS?` with ME `50,100` that stopped accepting messages at 50, so a modem that looks half empty can already be refusing delivery. With the archive off, the page shows exactly what the modem holds, including deletions made elsewhere (a phone, another tool).

### Format

- File `/etc/5gmodem/sms_arch.<path>.db`, one file per modem. Each message is a record: a header line `@<n>|<key16>|<added>|<part/total/ref>|<tz>`, then `T<time>`, `F<sender>` and the text, every text line behind one space. The prefixes make any text read back exactly (newlines, quotes, lines that start with `@`), with no escaping and no forks per record. The key (`md5(sender|time|text)`, 16 hex characters) deduplicates, and the number is a stable index for deleting. Archive numbers start at `ARCH_BASE` = 100000, so they never collide with modem indices: the number alone tells whether a delete is for the modem or only for the archive. `<added>` (epoch seconds) is when the router stored the message; the purge deadline counts from it.
- Size: until 3.9.43 the archive was a directory with one file per message (`<n>.<key16>`). On ubifs every small file takes a 4 KB block, so 56 messages of ~150 bytes used 224 KB, and 500 would use ~2 MB. As one file 500 messages take ~80 KB, which ubifs compresses further. The old directory is converted on first use (`_arch_ready`): numbers, keys and storage times are kept, so seen lists, forwarding marks and deadlines carry over.
- Writes: new records are appended; deletes and the trim rewrite the file through a temporary file and `mv`. Writers hold `flock` on fd 4 (`/tmp/5gmodem/archlock_<path>`). A record cut short by a power loss has no `F` line and is skipped on read.
- Limit: `archive_limit`, 10..2000, default 500 (200 before 3.9.43). When the archive merely duplicated MM memory, the limit was a fixed 200. With the purge, the archive is the only place messages live, so the user decides how many to keep.

### Merge rules (_arch_merge)

- The live list is merged into the archive on every read, and the archive is returned. A cache keyed by a signature of the live JSON and the directory listing (`/tmp/5gmodem/archmerge_*`) skips repeated merges.
- Unparsed PDUs are never archived. On a broken PDU `sms_tool` returns an entry with an `error` field and empty sender and text (reproduced: a SUBMIT PDU landed in modem memory and `recv` returned "error decoding pdu"). Archiving it would clutter the inbox. More importantly, such a message must never be purged from the modem, because another tool may still be able to read it.
- The merge counts occurrences, not mere presence. Time has minute precision, so the same text from the same sender in the same minute produces the same key. Without counting, the second message would disappear.
- A live modem index is handed to one archive entry only (`_arch_index`). The other duplicates get archive numbers.
- Deleting by live index removes exactly one archive file with that key, not every duplicate.
- The archive used to store the sender as `beeline\r`, `recv` returned it the same way, and the seen key built via `_nd_jesc` had the CR stripped. The keys never matched, so the notifier rediscovered the same three SMS every round (FM350, 2026-09-13). `_arch_read` now strips CR.
- The multipart fields `part`/`total`/`reference` are returned only when present. A `total: 1` out of nowhere would push the page and the bot into merging for no reason.

### Slot purge (archive-run)

`archive-run` is its own verb, called by `sessionwatch` after the notifier and the commands. A message must never be deleted from the modem just because someone opened a page. A message may be deleted from the modem only once:

1. it is in the archive, because otherwise a failed write would mean loss;
2. every enabled forwarding channel (tg/ntfy/hook) has confirmed delivery, since a channel marks a key only after confirmed delivery and the router's network may be down;
3. SMS commands have processed it, if they are enabled (`sms_cmd_done_file`, same key as `smscmd.sh`).

Conditions 2 and 3 used to be strict, and on real routers that recreated the very problem the purge exists for. With the notifier on and Telegram unreachable (common in Russia without a VPN on the router), the bot never confirmed anything, so no message was ever deleted and the modem filled up anyway. Now, after `ARCH_GRACE_MIN` (60 min) since the archive file's mtime, the message is deleted regardless. The guarantee holds, because with the archive on the archive is the source of truth, and the bot and the commands read through the bridge.

- `archive_purge=0` turns the purge off.
- On the MM path the purge is needed too. MM reads messages from the physical storage (usually the SIM) and never removes them, so the card fills up exactly as without MM. Since the archive was never offered to the user there, slots are freed only with an explicit `archive=1`. Otherwise the verb returns `{"result":"mm"}`.
- Messages that cannot be removed ("stuck") are logged at most once an hour, with a pointer to `smsbridge.sh archive-why`. That verb changes nothing: it prints the purge settings and the reason for every message still in the modem.

## Bulk delete (delete-start)

The inbox, conversation and selection controls share one queue. Delete all requires confirmation and only targets incoming messages from the displayed storage. The former settings action that issued a blanket modem wipe has been removed.

The page snapshots physical parts before merging messages. Before each batch it requests a fresh list with `recv <store> <port> verify` and checks the sender, timestamp, content and multipart fields against the original slots. Missing, ambiguous or changed slots stop the queue. OpenWrt checks the snapshot again after taking the AT or archive lock. A modem that only accepts a slot number cannot make the final check and deletion atomic.

`delete-start` accepts up to three indices per job. The page polls `delete-status` and pauses for 500 ms between jobs. Stop prevents further batches and lets an active batch finish. The worker yields to an occupied AT port and stops sending deletes after a timeout. It releases the port before processing the results. The background job still waits one second in the launcher to avoid an rpcd race with a detached child.

## Settings page notes (smssettings.js)

### Settings: keep hidden

Many fields are hidden while their parent switch is off. LuCI deletes options whose dependencies are not met, so values the user entered (mail credentials, token, whitelist) disappeared silently on every temporary toggle. Those options override `remove()` with a no-op, so the value stays until the user changes it. The security code (`cmd_secret`) is the deliberate exception: see [notifications.md](notifications.md#security-code).

### Other notes

- The package manager is detected with `fs.stat` on the binary rather than by trying to run each one. On apk firmwares, the failed attempts logged two `POST /cgi-bin/cgi-exec 404` lines per page view. A sent XHR cannot be suppressed from JS, and `fs.stat` leaves no console trace.
- The storage choice writes `storage_touched` only when the value changed (LuCI calls `write()` only on a diff).
- Background writes from the Inbox page (`sms_persist`: count, port) used to log `RPC call to uci/apply failed with ubus code 5` (NO_DATA). `uci.save()` is asynchronous, so `uci.apply()` ran before the changes reached staging, and an apply with nothing changed also answers NO_DATA. Only changed keys are written now, and apply runs only if something was written. Settings written from page buttons go straight to the config, because `uci.save` left a "unsaved changes" banner.

## SMS page (sms.js)

The SMS tab (`admin/modem/5gmodem/sms`, `view/modem5g/sms.js`, styles in `page-sms.css`) replaced the separate Inbox (`readsms`) and Outbox (`sendsms`) tabs. Both old menu entries stay without a title, so LuCI does not draw them as tabs, and their views only redirect: `readsms` to `sms`, `sendsms` to `sms#new` (the new-message screen). Bookmarks, the envelope on the Network page and old instructions keep working. `modemtabs.js` hides the tab in "Internet priorities only" mode by the substring `5gmodem/sms`.

- Layout: a header card (envelope with the unread count, transport badge, storage bar, SIM / modem memory switch, refresh, "mark read" and "New SMS"), then two panes: conversations on the left, the open conversation with a reply field on the right. On a phone (up to 700 px) the page shows one screen at a time (list, conversation, new message) and the browser Back button returns to the list; the root element carries `data-screen`.
- Conversations and contacts keep international country codes, even when two numbers share the same last ten digits. A local ten-digit sender uses the same configured prefix as a reply. With prefixing off, the local forms with `+7`, `7` or a domestic `8` still match the corresponding ten-digit number. Alphanumeric senders match by name. A masked number (`bnumber`) is grouped and answered by the real sender and only shown masked. Forwarding uses the masked form.
- The old card list is the "Feed" view (`data-view="feed"`). The page opens in Conversations and the view switch stays in the header next to the storage switch. The pen button opens a new SMS and `#new` opens the same composer. The list selection works on whole conversations or on individual messages in Feed. Inside an open conversation, the selection button enables checkboxes for received SMS. The Delete action uses the same deletion job and progress as Feed, including all slots of a multipart message.
- Opening a conversation by hand marks its messages read (`seen-add`, plus `markread` for transports with read flags). The conversation opened automatically on a wide screen is not marked, so a message nobody looked at does not lose its badge.
- New messages and retries use the current recipient and draft. Group sending requires an empty recipient field, a fresh contact list and confirmation. Legacy bundled contacts are excluded. Sending keeps the prefix rule, `sendport`, the group send over the contact list with the configured delay, GSM-7 / Unicode detection and the GSM-7 transliteration. The result is shown above the input: sent, queued (`sms queued:` from the bridge, with the queue size from `queue-list`) or the bridge error with a Retry button. A result the modem did not confirm (`SMS result is unknown`) gets no Retry, see the MT5700 notes above.
- Sent messages are not stored anywhere: they appear in the conversation only while the page is open.
- The modem pager (serial modems from `defmodems`) now sets both `readport` and `sendport`, so a reply leaves from the modem whose messages are on screen.
- Android phones (read-only storage): delete, "Read" and the input are hidden, forwarding stays.
- Settings: one collapsible block, `smssettings.tabbedPanel()`, with LuCI section tabs (storage, notifications, forwarding, SMS commands, sending). It is the same set of options the Inbox and Outbox panels had; `panel(group)` stays for the USSD and AT pages.

### Reading notes

- The list state (`loading`, `error`, messages) lives in one state object, and one function draws the list from it. Four independent places used to decide the list state and raced each other, which caused "messages appeared and then vanished". An error keeps the list already shown, since a stale list is better than an empty screen, and shows a warning above it. On an empty screen it draws its own error text: a read failure once looked exactly like "no messages" while the counter showed 3/3 (2026-08-10). The placeholder carries `data-state` (`loading`/`error`/`empty`).
- The list is cleared only after a successful parse. A truncated answer (port busy with metrics and dialing, which happens regularly on the FM350) used to throw in `JSON.parse` after the list had already been cleared.
- Selection is kept across redraws, because the list is rebuilt when the data changes and selected cards lost their state under the user's hands. Keys that disappear are dropped from the selection, so they do not revive on other cards. Feed cards are `<button>`s with no checkboxes, since an `<input>` inside a `<button>` is invalid. Indices of a merged message are kept joined with `-`.
- The first read starts right after `render()` built the page and keeps references to its elements, so it no longer waits for the list to appear in the DOM. In the old Inbox the read lived in `uci.load().then()` and raced `render()`: messages appeared only on the first auto-refresh tick, 15 s later.
- The last shown list is kept in `localStorage` (keyed by storage and port) for an instant warm render.
- The SMS LED is reset only if `smsled` is configured. Otherwise the write went to `/sys/class/leds/undefined/brightness` as an unhandled rejection (audit 2026-09-12).
- The port-missing popup shows once per page, because it used to multiply on every poll. The early exit on a missing port no longer shares the popup's one-shot flag: that flag was set before the first call, so the check never fired and the bridge was called with an empty port (audit 2026-09-12). HiLink modems need no port.
- Links: http(s) URLs, `www.*`, and bare domains such as `t.tb.ru/appand` and `unblock.t2.ru`, which operators send without a scheme. A domain needs an alphabetic TLD of 2-24 Latin letters, so `т.д.`, `1.5`, IP addresses and e-mail addresses do not match. Trailing punctuation is excluded. A link inside a card or bubble stops propagation and opens itself, because browsers need not handle `<a>` inside `<button>`.
- The SMS view uses the same phone formatter as the modem card. Only an eleven-digit sender starting with `+7` or `7` gets the `+7 (000) 000-00-00` layout. The receiving SIM cannot establish the sender's country. National numbers, other international prefixes, short codes, alphanumeric and masked senders keep their original form.

### XSS: text nodes

With a string as the third argument, LuCI's `E(tag, props, 'string')` sets `innerHTML`. The sender name comes from the operator (alphanumeric, up to 11 characters), so markup in it would run inside the router admin page. Sender and text are always passed as array children, which `dom.append` turns into text nodes (audit 2026-09-12).

## smspdu.sh (UCS2 SMS-SUBMIT encoder)

- `smspdu.sh needucs2 <text>` returns 0 if any byte is >= 0x80. The few ASCII characters outside GSM-7 are left to the modem.
- `smspdu.sh encode <number> <text>` prints `<TPDU length> <PDU>`, one line per part. It does not touch the port.
- It uses awk because the router has no iconv, python or perl, and this busybox build has no `od`. awk under `LC_ALL=C` reads a string as bytes, and a byte-to-number table is built with `sprintf("%c")`. UTF-8 is decoded to UTF-16BE by hand.
- The number is nibble-swapped as 3GPP 23.040 requires. TOA is 0x91 (international) or 0x81 (national), using the same rules as `_norm_num`. A number like `70000000000` declared national is rejected with `+CMS ERROR`.
- Parts: up to 70 UCS2 units fit a single message. With the 6-octet concatenation UDH, 134 of the 140 octets are left, which is 67 units per part. A surrogate pair (emoji) is never split across parts.
- The concatenation reference is uptime seconds mod 256, since the router clock may not be set.
- First octet: 0x11 (SUBMIT, relative VP) for a single part, 0x51 (adds UDHI) for multipart. PID 00, DCS 08, VP 0xAA. The length given to `AT+CMGS` counts octets without the leading SCA byte (`00`).


### Lock policy regression coverage (2026-11-07 audit)

The ordinary read-lock timeout fallback above is intentional and preserved: a failed `at_lock` alone must not suppress inbox reads. Long AT operations still suppress reads through `at_long_busy`. The PDU sender explicitly acquires the requested port's lock before encoding or writing; sending remains stricter than reading, including queue and fallback entry points. Offline regression tests cover both policies separately.

## HiLink SMS with debug AT ports

`hl_sms_web` in `lib.sh` decides SMS transport independently of `hl_web_metrics`. Huawei modems registered as `kind=hilink` keep the HTTP inbox, sent folder, counts, send and delete operations when debug composition exposes an AT metrics port. Their CPMS setup is also skipped: HTTP SMS storage is managed by the modem's API. Other serial-capable vendors retain their AT default unless an existing special web profile or an explicit HiLink/IP SMS port selects HTTP. Port defaults are loaded before the transport decision, and `smsopt` accepts valid IPv4/HiLink selections only for an active HiLink modem. Changing the selected SMS transport does not require a reboot or clearing the metrics AT port.

## Allowed senders of SMS commands

`smscmd.sh` compares the sender with the `cmd_phone` list by the tail of the number
(`_num_same`): the compared length is the shorter of the two numbers, 10 digits at most. So a
number stored without the country code or with a trunk prefix matches the international form in
countries with 10-digit and with 9-digit national numbers alike. Numbers under 7 digits (short
codes) must match exactly.
