# 5gmodem Web

Extract the entire ZIP into a private, writable folder. Keep the launcher next to
the app directory. Run as your desktop user. The browser opens on
http://127.0.0.1:8088/ on the local computer.

## Linux

Run `/usr/bin/python3 -EsB start.py` and stop with Ctrl+C. Use Python 3.11 or newer with PyGObject,
Gio, python-cryptography, ModemManager, NetworkManager, iproute2, BusyBox and awk.
Use system packages for your architecture (x86-64, ARM64 or ARMv7).

- Debian / Ubuntu — `sudo apt install python3-gi python3-cryptography modemmanager network-manager iproute2 busybox gawk`
- Fedora — `sudo dnf install python3-gobject python3-cryptography ModemManager NetworkManager iproute busybox gawk`
- Arch — `sudo pacman -S python-gobject python-cryptography modemmanager networkmanager iproute2 busybox gawk`

Start the network services appropriate for your system. The optional privileged
direct dialer, vendor tools and the GTK tray are separate from this Web archive.

## Windows

Double-click `5gmodem.exe` in the extracted x64 (amd64) or ARM64 folder.
Keep the entire folder together. Closing the browser leaves the tray running.
Click the signal bars to reopen Web. Right-click for SMS, Settings, monochrome
mode or Exit. The bars use the paired modem's signal while the Web session
is active. Dim bars indicate no reading. Launching the EXE again reopens Web.
Python is included. The dashboard lists Wi-Fi, Ethernet, USB and VPN interfaces.
Windows manages routing. To pair a router, enable LAN control in its Telemetry
settings, generate a one-time code and enter it with the router's private IPv4
address in Web settings. The PC must be on the same local network.
Use a separate code for each computer. Native Linux
dialers, serial AT ports and direct control of Windows WWAN are unavailable.

## Updates

Use Settings in the local browser. Only portable installs support replacement.
An update keeps user configuration outside the application. Restart from the
card or run the launcher again. To revert to the original bundled app, stop
the server and rename the file `current` to `current.old`. Older versions can
be deleted from `versions` while stopped. Keep the selected version and `app`.
