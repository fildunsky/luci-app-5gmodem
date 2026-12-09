DEST = $(DESTDIR)/usr/share/5gmodem/qmi-connectors
SELECTOR = ../root/usr/share/5gmodem/hp-qmi-connect.sh

.NOTPARALLEL:
.PHONY: compile clean install
compile:
	@if [ ! -d qmi-connectors ]; then \
		$(CC) $(CPPFLAGS) $(CFLAGS) $(LDFLAGS) -static -s -o qmi-connect qmi-connect.c; \
	fi

install:
	install -d "$(DEST)"
	@if [ -d qmi-connectors ]; then \
		install -m 755 qmi-connectors/* "$(DEST)/"; \
	else \
		id=$$(sh $(SELECTOR) --elf-id qmi-connect) && \
		install -m 755 qmi-connect "$(DEST)/$$id"; \
	fi

clean:
	rm -f qmi-connect
