# CI and releases

`.github/workflows/build.yml` builds and publishes releases; `build-cached.yml` is a manual experiment with a cached SDK; `sdk-cache.yml` keeps the SDK tarball warm.

## One build per package format

`luci-app-5gmodem` is `PKGARCH:=all`, so one build per package format fits every device. A 24.10 SDK produces the `.ipk` (that branch still uses opkg), a 25.12 SDK produces the `.apk`. The x86_64 SDK is only the builder.

Full release packages bundle static QMI proxy socket connectors selected by the
router's ELF architecture. Run `sh .github/scripts/build-qmi-connectors.sh`
before the SDK build to make a universal package. Without that bundle a local
SDK build compiles the connector for its target. Lite excludes the connectors.

`sdk-cache.yml` warms the helper cache on master for both release jobs.
`prepare-connectors.sh` verifies the build script, sources, selector and
all generated files together before reusing them. A miss or mismatch
rebuilds from source. After changing those inputs, compare the fresh
fingerprints from two clean builds before updating `expected` in the
script. Leaving the old fingerprint in place only disables reuse.

In the matrix, `sdk` is the tag of the `openwrt/sdk` image and must exist (it becomes the image name); `label` and `slug` are only the job name and the artifact name.

## Independent MediaTek helper packages

`5gmodem-mtk-at` has its own version and is distributed from
`dist/5gmodem-mtk-at/5gmodem-mtk-at.apk` and `.ipk` on master. App
releases sign that version and include it in the feed and release assets.
The helper is optional and an in-app update only upgrades it if already installed. Do not add helper download
instructions to README files or mention unchanged helper packages in release notes.
The app offers the download and installation instructions only for matching MTK
hardware when the executable helper is missing.

`build-mtk.yml` runs on master changes to the package or its build inputs, and
can also be dispatched manually. `mtk-dist.py check` compares a SHA-256 fingerprint
of all tracked package files (including executable bits), the helper workflow,
shared build/fetch scripts and the checker itself, plus checksums of both stored
packages. Unchanged inputs and packages skip the build. A source/build change or
a missing/corrupt package requires rebuilding both formats. Changes only under
`dist` do not trigger a build; dispatch the workflow to validate or repair them.

The helper job compiles static ARMv7 and AArch64 clients with
`build-usock.sh`, then packages them with the 25.12.7 APK and 24.10.8 IPK SDKs.
`STRIP` is disabled because the clients run on the MediaTek device rather than
the SDK target. Only after both builds succeed does the store job commit both
packages and `manifest.json` together. It rebases on current master and verifies
the fingerprint again before pushing, so a newer source change cannot receive
stale packages. Update the package version/release when its installed contents
change. The initial stored version 1.2-r1 comes from the published v3.9.24 assets;
their SHA-256 digests were verified against GitHub's release metadata.

`fast-build.sh` builds only the package arguments supplied by the caller; its
default is `luci-app-5gmodem`. All SDK jobs use `fetch-sdk.sh` to verify both
cached and freshly downloaded archives against the same pinned SHA-256.

The universal LuCI build keeps the feed metadata intact, builds the
toolchain and LuCI host tools first, then uses `NO_DEPS=1` for the
application target alone. Runtime packages such as modem drivers are
installed by apk or opkg. When adding a build dependency, include it in
the prerequisites in `fast-build.sh` and check both output formats.

The application disables CSSTidy because the pinned versions rewrite
nested CSS rules incorrectly. `check-luci-packages.sh` extracts Full
and Lite to check their stylesheets, JavaScript and native helpers.

## Updating SDK versions

Obtain `sha256sums` and `sha256sums.asc` from the target directory for each
release. Verify the detached signature against the trusted OpenWrt build
key before copying the exact SDK filename and digest into `fetch-sdk.sh`.
Update the matrices in the release, MTK, cache warmup and manual build
workflows together. Unknown versions fail before any archive is downloaded.
Pin each external action to the full commit of its reviewed release.
Check the signing tool wrappers and shared libraries in `release-build.sh`
against each new SDK. Test signing and verification with disposable keys.

## Pull requests

`test.yml` runs syntax checks, Python and JavaScript regressions, Debian
tests, the native MediaTek bridge with a simulated modem, and CCMNI scenarios.
A separate job runs the BusyBox profile suite. The workflow uses read-only
repository permissions and does not sign packages or publish artifacts.
The tests for the AT bridge require local Unix sockets and a PTY.

## Preparing a release

Bump `PKG_VERSION` in `luci-app-5gmodem/Makefile` and keep `PKG_RELEASE=1` for a new version. Update the shared LuCI module `API` values and `fresh.check()` version together so cached pages reload their dependencies. Run the relevant behavior checks, JavaScript/shell syntax checks, translation checks and embedded icon validation before committing.

Describe user-visible changes in the English release body and all translations. Mention which platforms receive packages only when availability changes. A Linux preview change alone does not require an OpenWrt-only disclaimer.

In `notes-ru.txt`, use short passive participles that agree with the noun, as in «Исправлено отображение сигнала», «Добавлена поддержка модема» and «Обновлены профили». Avoid «Исправили», «Добавили» and similar first-person forms.

Use an English release body and attach separate UTF-8 translations named `notes-ru.txt`, `notes-id.txt`, `notes-ja.txt`, `notes-vi.txt`, `notes-zh_Hans.txt` and `notes-zh_Hant.txt` to the draft. These names match `update.sh check <language>`; each translated file must fit its 8192-byte limit. Create the draft with notes and translations before pushing the `v<version>` tag. The publication job runs `.github/scripts/check-release-notes.py` and refuses to publish unless the English body is nonempty and every translated asset is uploaded, nonempty and at most 8192 bytes. The workflow reuses that draft and publishes it only after both package formats are ready. Do not update README install links before the packages have been published.

After pushing the release tag, report that the release has been handed off to CI and finish the task. Do not wait for builds, poll their status, or monitor publication unless the user explicitly asks. CI builds the packages, deploys the signed package feeds and publishes the release.

## Signed feeds and release assets

The Pages project uses GitHub Actions as its deployment source. The production
`package-signing` and `github-pages` environments are limited to release tags
matching `v*`. Keep the following in the `package-signing` environment:

- Secrets `APK_SIGN_KEY` (P-256 private PEM) and `OPKG_SIGN_KEY` (usign secret key).
- Variables `OPKG_PUBLIC_KEY` (the complete usign public key), `APK_KEY_SHA256`
  and `OPKG_KEY_SHA256` (SHA-256 of the exact public key files).

Keep a secure offline copy of the private keys. Generate an APK key with
`openssl ecparam -name prime256v1 -genkey -noout -out apk.sec` and derive its
public key using `openssl pkey -in apk.sec -pubout -out apk.pem`. Generate
the opkg pair with `usign -G -p usign.pub -s usign.sec`. Key rotation also
requires updating the pinned public-key hashes in the English and Russian
READMEs and the opkg key path in the sysupgrade keep file.

The signing job uses the matching SDK host tools to sign and verify every APK,
the APK index, and the opkg index. A
separate usign-signed checksum manifest authenticates individual IPKs for
the in-app updater and for offline verification. The attach job uses a
write-scoped token to validate the draft release notes before uploading the
signed archives. It also builds `latest.json` with the English notes, package
names, sizes and SHA-256 digests from the signed feed. The six translations
and the signed IPK checksum manifest go under `updates/<tag>/`. LuCI checks
Pages first. A missing or invalid index falls back to GitHub Releases.
If an individual download fails, the updater requests that same tag from
the API, even when a newer release has appeared. APK signature and identity checks and IPK manifest
verification apply to both sources. The Pages job deploys the signed feed before
the publish job promotes the draft to latest.

Release assets keep the existing filenames so older updaters can find them.
Translation release filenames are version-independent while the feed
retains the versioned filenames expected by package managers. The package
installs its bundled public key and registers the corresponding feed without
overriding existing repository entries. Automatic registration requires signature
checking to be enabled on opkg. The first update from a pre-signing
updater uses its legacy verification rules. To verify the first update as
well, use the signed feed instructions in the README.

If the signed assets were attached and the feed deployed but release
publication failed, retry publication with
`gh workflow run build.yml -f publish_tag=v<version>`.
Until publication, `releases/latest` still identifies the previous release.

## Failure logs

When the build fails, the job prints the compile log of the first failing package: the top-level `Error 2` says nothing.

## SSH installer

The release job publishes the same `install.sh` and `install.sh.sha256` on Pages and
in the release. The BusyBox script embeds the package's public keys and
`feed-key.sh`. The two SSH commands in each of the English and Russian READMEs
pin the SHA-256 of the entire script before execution.

After changing a key, the feed helper, the generator or `install.sh.in`, run
`python3 .github/scripts/build-installer.py --update-readmes` and review the
digest changes. Run `python3 .github/scripts/build-installer.py > /tmp/install.sh`
to reproduce the asset. A stale README pin stops the build. While Pages still
serves an older installer, use the manual instructions or the commands from the
last published tag.

## Cached SDK experiment (`build-cached.yml`)

The manual build unpacks the verified SDK on the runner. It caches
`staging_dir`, `build_dir` and `dl` separately from the tarball to reuse
the compiled dependencies. The key combines the SDK digest and the package
Makefile hash. Fallback caches must match the SDK digest.

## Portable Web builds

Run **Build 5gmodem Web** manually or push changes to the desktop directory
on master or a `codex/web-*` branch. The `web-portable` artifact contains a
Linux ZIP for system Python and two Windows ZIPs with pinned Python runtimes.
Smoke tests start the unpacked server on Linux and Windows x64 and ARM64.

Tag builds also call this workflow. Until the Windows preview has been
tested manually, leave the repository variable `PUBLISH_WEB` unset.
Set it to `1` to require all Web jobs to succeed before signing, include
the three packages and `5gmodem-web.json` in the release and publish them
under `web/` on Pages. The Web index uses the existing P-256 signing key
with a dedicated message prefix. The launcher checks the signature, version,
target, length and SHA-256 before switching to a new directory.
