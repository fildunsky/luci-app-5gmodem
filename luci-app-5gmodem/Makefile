#
# Copyright 2021-2025 Rafał Wabik - IceG - From eko.one.pl forum
# Copyright 2026 Fil Dunsky t.me/openwrt_fun
#
# Licensed to the GNU General Public License v3.0.
#

include $(TOPDIR)/rules.mk

PKG_NAME:=luci-app-5gmodem
LUCI_TITLE:=LuCI support for 5G modems (info, SMS, USSD, AT)
MAINTAINER:=Fil Dunsky <filipp.dunsky@gmail.com>
LUCI_DESCRIPTION:=LuCI interface for modems: connection info, diagnostics, SMS, USSD codes and AT commands. \
	Optional eSIM (eUICC) profile management when the lpac package is installed.
# OpenWrt's base BusyBox provides the flock applet used by the modem scripts.
LUCI_DEPENDS:=+sms-tool +comgt +kmod-usb-serial +kmod-usb-serial-option \
	+kmod-usb-serial-qualcomm +qmi-utils +modemmanager \
	+luci-proto-mbim +luci-proto-qmi +luci-proto-modemmanager \
	+kmod-usb-net-rndis +kmod-usb-net-cdc-ether +kmod-usb-net-cdc-mbim +kmod-usb-net-qmi-wwan \
	+kmod-usb-net-huawei-cdc-ncm \
	+usb-modeswitch +kmod-usb-acm \
	+curl +adb \
	+coreutils-stty \
	+mbim-utils
LUCI_PKGARCH:=all
# CSSTidy in the 24.10 and 25.12 SDKs breaks nested selectors and media
# queries. Keep the same stylesheets as the Web dashboard.
LUCI_MINIFY_CSS:=0
PKG_VERSION:=4.3.4
PKG_RELEASE:=1
PKG_PROVIDES:=luci-5gmodem-ui
# The universal packages contain already stripped static connector binaries.
STRIP:=:
RSTRIP:=:
PKG_PO_VERSION:=$(PKG_VERSION)-r$(PKG_RELEASE)
override PKG_FIXUP_DEPENDS = $(PKG_DEFAULT_DEPENDS) $(filter-out $(PKG_DEFAULT_DEPENDS), \
	$(if $(filter luci-i18n-5gmodem-%,$(1)),$(patsubst $(PKG_NAME),$(PKG_PROVIDES),$(2)),$(2)))

define Package/luci-app-5gmodem/conffiles
/etc/config/5gmodem
/etc/5gmodem-private/maps.json
/etc/5gmodem/modem/atcmmds.user
/etc/5gmodem/modem/atcmmds/*.user
/etc/5gmodem/modem/phonebook.user
/etc/5gmodem/modem/ussdcodes.user
/etc/5gmodem/modem/ussdcodes/*.user
endef

define Package/luci-app-5gmodem/postinst
chmod +x "$${IPKG_INSTROOT}"/usr/share/5gmodem/*.sh 2>/dev/null
chmod 700 "$${IPKG_INSTROOT}"/usr/share/5gmodem/fcc-unlock.sh 2>/dev/null
chmod +x "$${IPKG_INSTROOT}"/etc/init.d/5gmodem-api "$${IPKG_INSTROOT}"/usr/share/5gmodem/usb-bridge/api "$${IPKG_INSTROOT}"/usr/share/5gmodem/lpac-compat/uqmi 2>/dev/null
chmod +x "$${IPKG_INSTROOT}"/usr/libexec/rpcd/5gmodem_maps 2>/dev/null
chmod +x "$${IPKG_INSTROOT}"/lib/netifd/proto/*.sh 2>/dev/null
chmod +x "$${IPKG_INSTROOT}"/etc/hotplug.d/usb/71-5gmodem-resolve 2>/dev/null
chmod +x "$${IPKG_INSTROOT}"/etc/hotplug.d/tty/05-5gmodem-noat 2>/dev/null
chmod +x "$${IPKG_INSTROOT}"/etc/uci-defaults/*.sh 2>/dev/null
chmod +x "$${IPKG_INSTROOT}"/etc/init.d/5gmodem-mm-inhibit 2>/dev/null
chmod +x "$${IPKG_INSTROOT}"/etc/init.d/5gmodem-leds 2>/dev/null
chmod +x "$${IPKG_INSTROOT}"/etc/init.d/5gmodem-antenna 2>/dev/null
chmod +x "$${IPKG_INSTROOT}"/etc/init.d/5gmodem-btnleds 2>/dev/null
chmod +x "$${IPKG_INSTROOT}"/etc/init.d/5gmodem-usbports 2>/dev/null
chmod +x "$${IPKG_INSTROOT}"/etc/init.d/5gmodem-sessionwatch 2>/dev/null
chmod +x "$${IPKG_INSTROOT}"/etc/init.d/5gmodem-gpsfeed 2>/dev/null
_5gm_step() {
	[ -f /tmp/5gmodem/update.pid ] && echo "$$1" > /tmp/5gmodem/update.step 2>/dev/null
	return 0
}
[ -n "$${IPKG_INSTROOT}" ] || {
	for _5gm_f in /etc/hotplug.d/*/*5gmodem*.apk-new /etc/hotplug.d/*/*5gmodem*-opkg; do
		[ -f "$$_5gm_f" ] || continue
		case "$$_5gm_f" in
			*.apk-new) mv -f "$$_5gm_f" "$${_5gm_f%.apk-new}" 2>/dev/null ;;
			*-opkg) mv -f "$$_5gm_f" "$${_5gm_f%-opkg}" 2>/dev/null ;;
		esac
	done
}
[ -n "$${IPKG_INSTROOT}" ] || {
	_ja_pkg=0
	apk info -e luci-i18n-5gmodem-ja >/dev/null 2>&1 && _ja_pkg=1
	opkg status luci-i18n-5gmodem-ja 2>/dev/null | grep -q "install ok installed" && _ja_pkg=1
	[ "$$_ja_pkg" = 1 ] || rm -f /usr/lib/lua/luci/i18n/5gmodem.ja.lmo
}
for _lmo in "$${IPKG_INSTROOT}"/usr/share/5gmodem/i18n/5gmodem.*.lmo; do
	[ -f "$$_lmo" ] || continue
	mkdir -p "$${IPKG_INSTROOT}/usr/lib/lua/luci/i18n"
	cp "$$_lmo" "$${IPKG_INSTROOT}/usr/lib/lua/luci/i18n/"
done
[ -n "$${IPKG_INSTROOT}" ] || {
	if [ -f /etc/uci-defaults/57-5gmodem-at-favorites.sh ]; then
		sh /etc/uci-defaults/57-5gmodem-at-favorites.sh || logger -t 5gmodem "could not initialize AT favorites"
	fi
	/usr/share/5gmodem/feed-key.sh || logger -t 5gmodem "could not configure the signed package feed"
	rm -f /tmp/luci-indexcache*
	rm -rf /tmp/luci-modulecache/
	_5gm_step network
	/etc/init.d/rpcd reload 2>/dev/null
	_5gm_step modems
	mkdir -p /tmp/5gmodem 2>/dev/null
	if command -v setsid >/dev/null 2>&1; then
		setsid /usr/share/5gmodem/postinst-bg.sh "$$PPID" </dev/null >/dev/null 2>&1 &
	else
		/usr/share/5gmodem/postinst-bg.sh "$$PPID" </dev/null >/dev/null 2>&1 &
	fi
	_5gm_step cache
	_5gm_ts=$$(( 2114380800 + $$(date +%s) % 31536000 ))
	find /www/luci-static/resources/view/modem5g \
		/www/luci-static/resources/view/status \
		/www/luci-static/resources/sms-tool-5gm \
		/www/luci-static/resources/5gmodem \
		/www/luci-static/resources/protocol/fibocom.js \
		/www/luci-static/resources/protocol/qmiraw.js \
		/www/luci-static/resources/protocol/mbimp.js \
		/www/luci-static/resources/icons -exec touch -d "@$$_5gm_ts" {} + 2>/dev/null
	if command -v setsid >/dev/null 2>&1; then
		setsid /usr/share/5gmodem/postinst-logout.sh "$$PPID" </dev/null >/dev/null 2>&1 &
	else
		/usr/share/5gmodem/postinst-logout.sh "$$PPID" </dev/null >/dev/null 2>&1 &
	fi
}
exit 0
endef

define Package/luci-app-5gmodem/prerm
#!/bin/sh
if [ -z "$${IPKG_INSTROOT}" ]; then
	rm -f /usr/lib/lua/luci/i18n/5gmodem.ru.lmo
	if [ "$${PKG_UPGRADE}" != 1 ] && [ "$$2" != upgrade ] && [ "$$1" != upgrade ] && [ -x /usr/share/5gmodem/usb-compat.sh ]; then
		/usr/share/5gmodem/usb-compat.sh cleanup || echo "5gmodem USB cleanup failed" >&2
	fi
	if [ "$${PKG_UPGRADE}" != 1 ] && [ "$$2" != upgrade ] && [ "$$1" != upgrade ] && [ -x /usr/share/5gmodem/smscron.sh ]; then
		/usr/share/5gmodem/smscron.sh cleanup || echo "5gmodem SMS schedule cleanup failed" >&2
	fi
fi
exit 0
endef

LUCI_LANG.id:=Bahasa Indonesia (Indonesian)


define Build/Prepare/luci-app-5gmodem
	$(INSTALL_DIR) $(PKG_BUILD_DIR)/root/usr/share/5gmodem/i18n
	po2lmo $(CURDIR)/po-ru/5gmodem.po \
		$(PKG_BUILD_DIR)/root/usr/share/5gmodem/i18n/5gmodem.ru.lmo
endef

include $(TOPDIR)/feeds/luci/luci.mk

define Package/luci-app-5gmodem-lite
  SECTION:=luci
  CATEGORY:=LuCI
  SUBMENU:=3. Applications
  TITLE:=$(LUCI_TITLE) (lite)
  URL:=$(LUCI_URL)
  MAINTAINER:=$(MAINTAINER)
  DEPENDS:=+sms-tool +coreutils-stty
  PROVIDES:=$(PKG_PROVIDES)
  PKGARCH:=all
  CONFLICTS:=luci-app-5gmodem
endef

define Package/luci-app-5gmodem-lite/description
  $(LUCI_DESCRIPTION)

  Lite build for low-flash devices: requires only sms-tool. Metrics, SMS, USSD,
  band control and the AT console work; the QMI/MBIM interface protocols and the
  phone number read through mmcli are not available. Do not install it over a
  router that runs a QMI or MBIM modem - the package manager would drop those
  packages as orphans.
endef

Package/luci-app-5gmodem-lite/conffiles = $(Package/luci-app-5gmodem/conffiles)
define Package/luci-app-5gmodem-lite/install
	$(call Package/luci-app-5gmodem/install,$(1))
	rm -f $(1)/usr/share/5gmodem/hp-thermal.uc
	rm -f $(1)/usr/share/5gmodem/hp-qmi-connect.sh
	rm -rf $(1)/usr/share/5gmodem/qmi-connectors
endef

Package/luci-app-5gmodem-lite/postinst = $(Package/luci-app-5gmodem/postinst)
Package/luci-app-5gmodem-lite/prerm = $(Package/luci-app-5gmodem/prerm)

$(eval $(call BuildPackage,luci-app-5gmodem-lite))

# call BuildPackage - OpenWrt buildroot signature
