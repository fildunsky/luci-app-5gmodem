# Rules for AI agents working on luci-app-5gmodem

This repository is public: anything committed or pushed is published and stays in the
history. Follow these rules strictly.

## Privacy
- Do not name people in code, docs, commit messages or release notes: no nicknames,
  real names, issue reporters or fork authors. Write "a field report", "the reporter".
- Do not publish identifiers or personal details: IMEI, IMSI, ICCID, EID, serial
  numbers, phone numbers, addresses, account data, details of anyone's own devices.
  Use obviously synthetic values in tests (`000000000000000`, `123456789012345`).
- Investigation notes and audits stay local (`docs/audits/` is ignored). Do not add
  them to the repository and do not link to them from public docs.
- Files named `*.local.md` and `.claude/settings.local.json` are private; never commit them.

## Git
- Do not commit or push unless the maintainer asks for it.
- Before a release, inspect every worktree for staged, unstaged, and untracked work. Include all in-scope pending fixes and verify them in the release candidate before pushing the tag.
- Before releasing, read `docs/subsystems/ci.md`. Prepare the English release body and all six UTF-8 translation assets (`ru`, `id`, `ja`, `vi`, `zh_Hans`, `zh_Hant`) on the draft, then run `.github/scripts/check-release-notes.py <tag>` before pushing the tag. Do not publish English-only notes as a substitute for the translations.
- Never bypass hooks (`--no-verify`, `-n`, `core.hooksPath`), never force-add ignored
  files, never rewrite history or force-push without an explicit order.
- If a hook blocks a commit or push, fix the content instead of working around it.

## Public text
- Issue and PR comments and release notes are public too: agree on the text with the
  maintainer before posting.
- In Russian release notes, describe the result using forms such as «Исправлено»,
  «Добавлена» or «Обновлены», matching the noun in gender and number. Avoid
  first-person wording such as «Исправили» and «Добавили».
- In all languages, omit routine reminders that packages are only built for
  OpenWrt. Mention platform availability when it changes.
