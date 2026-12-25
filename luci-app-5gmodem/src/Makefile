DEST = $(DESTDIR)/usr/share/5gmodem/qmi-connectors
SELECTOR = ../root/usr/share/5gmodem/hp-qmi-connect.sh

.NOTPARALLEL:
.PHONY: compile clean install
compile:
	@if [ -f fg360-mipc.prebuilt ]; then \
		install -m 755 fg360-mipc.prebuilt fg360-mipc; \
	elif [ ! -f fg360-mipc ] && $(CC) -dumpmachine | grep -q '^aarch64.*musl'; then \
		$(CC) $(CPPFLAGS) $(CFLAGS) $(LDFLAGS) -s -o fg360-mipc fg360-mipc.c -ldl; \
	fi
	@if [ ! -d qmi-connectors ]; then \
		$(CC) $(CPPFLAGS) $(CFLAGS) $(LDFLAGS) -static -s -o qmi-connect qmi-connect.c; \
	fi

install:
	install -d "$(DEST)"
	@if [ -d qmi-connectors ] || [ -f fg360-mipc ]; then \
		install -m 755 fg360-mipc "$(DESTDIR)/usr/share/5gmodem/fg360-mipc"; \
	fi
	@if [ -d qmi-connectors ]; then \
		install -m 755 qmi-connectors/* "$(DEST)/"; \
	else \
		id=$$(sh $(SELECTOR) --elf-id qmi-connect) && \
		install -m 755 qmi-connect "$(DEST)/$$id"; \
	fi

clean:
	rm -f qmi-connect fg360-mipc
