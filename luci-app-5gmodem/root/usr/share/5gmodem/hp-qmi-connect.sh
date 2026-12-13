#!/bin/sh

# Key by userspace ELF machine, class and byte order. In particular uname
# reports "mips" for both MIPS byte orders.
elf_id() {
	local class machine
	class=$(od -An -tu1 -j4 -N2 "$1") || return 1
	machine=$(od -An -tu1 -j18 -N2 "$1") || return 1
	set -- $class $machine
	[ "$#" = 4 ] || return 1
	printf '%s-%s-%s-%s\n' "$@"
}

if [ "$1" = --elf-id ]; then
	elf_id "$2"
	exit $?
fi

id=$(/usr/bin/ucode -e '
	import * as fs from "fs";
	let header = fs.open("/bin/busybox")?.read(20);
	if (length(header) != 20 || substr(header, 0, 4) != chr(127) + "ELF") exit(1);
	printf("%d-%d-%d-%d", ord(header, 4), ord(header, 5), ord(header, 18), ord(header, 19));
') || exit 1
if [ "$2" = mbim-proxy ]; then
	[ -x "/usr/share/5gmodem/qmi-connectors/$id" ] || exit 127
	exec "/usr/share/5gmodem/qmi-connectors/$id" "$1" mbim-proxy "$3"
fi
exec "/usr/share/5gmodem/qmi-connectors/$id" "$1"
