#!/bin/sh
set -eu

launcher=$(readlink -f "$0")
directory=${launcher%/*}

activate() {
    dbus-send --system --print-reply --reply-timeout=2000 --dest=org.freedesktop.DBus \
        /org/freedesktop/DBus org.freedesktop.DBus.StartServiceByName \
        "string:$1" uint32:0 >/dev/null 2>&1
}

# On the Debian SysV image D-Bus activation may be unavailable.
# The LCD backend launches this script as root without arguments.
if { [ "$#" -eq 0 ] || [ "${1:-}" = --watchdog ]; } && [ "$(id -u)" -eq 0 ]; then
    if [ -x /usr/lib/polkit-1/polkitd ] && ! activate org.freedesktop.PolicyKit1; then
        start-stop-daemon --start --quiet --oknodo --background --chuid polkitd \
            --exec /usr/lib/polkit-1/polkitd -- --no-debug || :
        for attempt in 1 2 3; do
            activate org.freedesktop.PolicyKit1 && break
            sleep 1
        done
    fi
    if ! mmcli --timeout=2 -L >/dev/null 2>&1; then
        activate org.freedesktop.ModemManager1 ||
            start-stop-daemon --start --quiet --oknodo --background --exec /usr/sbin/ModemManager -- --log-level=WARN || :
        for attempt in 1 2 3 4 5; do
            mmcli --timeout=2 -L >/dev/null 2>&1 && break
            sleep 1
        done
    fi
fi

if [ "${1:-}" = --watchdog ]; then
    exec /usr/bin/python3 -B "$directory/almond-watchdog.py"
fi
exec /usr/bin/python3 -B "$directory/almond-lcd.py" "$@"
