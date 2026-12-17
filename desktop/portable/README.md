# 5gmodem Web

Extract the entire ZIP into a private, writable folder. Keep the launcher next to
the app directory. Run as your desktop user. The browser opens on
http://127.0.0.1:8088/ and the server stops with Ctrl+C.

## Linux

Run `/usr/bin/python3 -EsB start.py`. Use Python 3.11 or newer with PyGObject,
Gio, python-cryptography, ModemManager, NetworkManager, iproute2, BusyBox and awk.
Use system packages for your architecture (x86-64, ARM64 or ARMv7).

- Debian / Ubuntu — `sudo apt install python3-gi python3-cryptography modemmanager network-manager iproute2 busybox gawk`
- Fedora — `sudo dnf install python3-gobject python3-cryptography ModemManager NetworkManager iproute busybox gawk`
- Arch — `sudo pacman -S python-gobject python-cryptography modemmanager networkmanager iproute2 busybox gawk`

Start the network services appropriate for your system. The optional privileged
direct dialer, vendor tools and the GTK tray are separate from this Web archive.

## Windows

Run `5gmodem.cmd` from the extracted x64 (amd64) or ARM64 package.
Python is included. This preview uses Windows USB network adapters and the
paired 5gmodem router API. Windows manages the connection. Native Linux
dialers, serial AT ports and direct control of Windows WWAN are unavailable.

## Updates

Use Settings in the local browser. Only portable installs support replacement.
An update keeps user configuration outside the application. Restart from the
card or run the launcher again. To revert to the original bundled app, stop
the server and rename the file `current` to `current.old`. Older versions can
be deleted from `versions` while stopped. Keep the selected version and `app`.
