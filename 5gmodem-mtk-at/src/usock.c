#define _GNU_SOURCE
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <signal.h>
#include <termios.h>
#include <time.h>
#include <sys/file.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <sys/un.h>
#include <sys/select.h>

#define MUX_SOCK "/var/run/5gm-atci.sock"
#define MAXCL 8

static const char *mux_path(void)
{
	const char *p = getenv("USOCK_MUX");

	return p && *p ? p : MUX_SOCK;
}

static int sock_open(const char *path)
{
	struct sockaddr_un a;
	int fd = socket(AF_UNIX, SOCK_STREAM, 0);

	if (fd < 0)
		return -1;
	memset(&a, 0, sizeof(a));
	a.sun_family = AF_UNIX;
	strncpy(a.sun_path, path, sizeof(a.sun_path) - 1);
	if (connect(fd, (struct sockaddr *)&a, sizeof(a)) < 0) {
		close(fd);
		return -1;
	}
	return fd;
}

static int write_all(int fd, const char *b, int n)
{
	while (n > 0) {
		int w = write(fd, b, n);

		if (w < 0) {
			if (errno == EINTR)
				continue;
			return -1;
		}
		if (!w)
			return -1;
		b += w;
		n -= w;
	}
	return 0;
}

static int end_open(const char *path)
{
	struct stat st;
	char b[4096];
	int fd;

	if (stat(path, &st) < 0 || !S_ISCHR(st.st_mode))
		return sock_open(path);
	fd = open(path, O_RDWR | O_NOCTTY | O_NONBLOCK);
	if (fd < 0)
		return -1;
	while (read(fd, b, sizeof(b)) > 0)
		;
	fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) & ~O_NONBLOCK);
	return fd;
}

static void urc_log(const char *b, int n)
{
	const char *p = getenv("USOCK_URC");
	struct stat st;
	int fd, fl = O_WRONLY | O_CREAT | O_APPEND;

	if (!p || !*p)
		return;
	if (stat(p, &st) == 0 && st.st_size > 65536)
		fl |= O_TRUNC;
	fd = open(p, fl, 0644);
	if (fd < 0)
		return;
	write_all(fd, b, n);
	close(fd);
}

static int sock_listen(const char *path)
{
	struct sockaddr_un a;
	int fd = socket(AF_UNIX, SOCK_STREAM, 0);

	if (fd < 0)
		return -1;
	unlink(path);
	memset(&a, 0, sizeof(a));
	a.sun_family = AF_UNIX;
	strncpy(a.sun_path, path, sizeof(a.sun_path) - 1);
	if (bind(fd, (struct sockaddr *)&a, sizeof(a)) < 0 || listen(fd, MAXCL) < 0) {
		close(fd);
		return -1;
	}
	fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) | O_NONBLOCK);
	return fd;
}

static int poll_drain(int fd, char *b, int sz)
{
	fd_set rf;
	struct timeval tv = { 0, 0 };

	FD_ZERO(&rf);
	FD_SET(fd, &rf);
	if (select(fd + 1, &rf, NULL, NULL, &tv) <= 0)
		return 0;
	return read(fd, b, sz);
}

static int final_result(const char *s)
{
	return strstr(s, "\nOK") || strstr(s, "OK\r") == s || strstr(s, "ERROR") ||
		strstr(s, "NO CARRIER");
}

static int one_shot(int argc, char **argv)
{
	char buf[4096], acc[8192];
	int fd, n, ms, al = 0;
	fd_set rf;
	struct timeval tv;
	struct stat st;

	ms = argc > 3 ? atoi(argv[3]) : 3000;
	fd = -1;
	if (!getenv("USOCK_DIRECT") && access(mux_path(), F_OK) == 0)
		fd = sock_open(mux_path());
	if (fd < 0)
		fd = end_open(argv[1]);
	if (fd < 0) {
		perror("connect");
		return 1;
	}
	if (fstat(fd, &st) == 0 && S_ISCHR(st.st_mode)) {
		for (n = 0; flock(fd, LOCK_EX | LOCK_NB) < 0 && n < 400; n++)
			usleep(50000);
		while (poll_drain(fd, buf, sizeof(buf)) > 0)
			;
	}
	n = strlen(argv[2]);
	if (n > (int)sizeof(buf) - 2)
		n = sizeof(buf) - 2;
	memcpy(buf, argv[2], n);
	buf[n++] = '\r';
	for (al = 0; write_all(fd, buf, n) < 0; al++) {
		if (errno != EIO || al >= 60) {
			perror("write");
			return 1;
		}
		usleep(50000);
	}
	al = 0;
	for (;;) {
		FD_ZERO(&rf);
		FD_SET(fd, &rf);
		tv.tv_sec = ms / 1000;
		tv.tv_usec = (ms % 1000) * 1000;
		if (select(fd + 1, &rf, NULL, NULL, &tv) <= 0)
			break;
		n = read(fd, buf, sizeof(buf));
		if (n <= 0)
			break;
		fwrite(buf, 1, n, stdout);
		fflush(stdout);
		if (al + n < (int)sizeof(acc) - 1) {
			memcpy(acc + al, buf, n);
			al += n;
			acc[al] = 0;
			if (strstr(acc, "\nOK") || strstr(acc, "ERROR"))
				break;
		}
		ms = 1000;
	}
	close(fd);
	return 0;
}

static int pty_make(const char *link, int *slave)
{
	struct termios t;
	unsigned int pn;
	int m = posix_openpt(O_RDWR | O_NOCTTY);

	if (m < 0 || grantpt(m) < 0 || unlockpt(m) < 0 || ioctl(m, TIOCGPTN, &pn) < 0)
		return -1;
	unlink(link);
	*slave = -1;
	if (symlink(ptsname(m), link) == 0)
		*slave = open(link, O_RDWR | O_NOCTTY);
	if (*slave < 0) {
		unlink(link);
		if (mknod(link, S_IFCHR | 0660, makedev(136 + pn / 256, pn % 256)) < 0)
			return -1;
		*slave = open(link, O_RDWR | O_NOCTTY);
	}
	if (*slave < 0)
		return -1;
	fcntl(m, F_SETFL, fcntl(m, F_GETFL) | O_NONBLOCK);
	if (tcgetattr(*slave, &t) == 0) {
		cfmakeraw(&t);
		tcsetattr(*slave, TCSANOW, &t);
	}
	return m;
}

struct src {
	int fd;
	int pty;
	char in[8192];
	int il;
};

/* Only one command can own the modem. Keep at most one read pending and
 * resume the modem read after delivering it or detaching the receiver. */
struct reply {
	char data[4096];
	int sent, len, final;
	time_t started;
};

static time_t monotonic_sec(void)
{
	struct timespec ts;
	clock_gettime(CLOCK_MONOTONIC, &ts);
	return ts.tv_sec;
}

enum { IDLE = -1, DRAIN = -2 };

static void release_client(struct src *s, int owner)
{
	if (owner < 0)
		return;
	s[owner].il = 0;
	if (!s[owner].pty) {
		close(s[owner].fd);
		s[owner].fd = -1;
	}
}

static int flush_reply(struct reply *out, int fd)
{
	int n = write(fd, out->data + out->sent, out->len - out->sent);
	if (n < 0 && (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK))
		return 0;
	if (n <= 0)
		return -1;
	out->sent += n;
	return out->sent == out->len;
}

static int bridge(const char *spath, const char *link)
{
	struct src s[MAXCL + 1];
	struct reply out = {0};
	char buf[4096], acc[8192];
	int m, sl, ls, r = -1, owner = IDLE, prompt = 0, al = 0, n, i, j, mx;
	time_t last = 0;
	fd_set rf, wf;
	struct timeval tv;

	signal(SIGPIPE, SIG_IGN);
	m = pty_make(link, &sl);
	if (m < 0) {
		perror("pty");
		return 1;
	}
	ls = sock_listen(mux_path());
	for (i = 0; i <= MAXCL; i++)
		s[i].fd = -1;
	s[0].fd = m;
	s[0].pty = 1;
	s[0].il = 0;
	for (;;) {
		FD_ZERO(&rf);
		FD_ZERO(&wf);
		mx = -1;
		if (out.len) {
			mx = s[owner].fd;
			FD_SET(mx, &wf);
		} else if (owner == IDLE) {
			for (i = 0; i <= MAXCL; i++)
				if (s[i].fd >= 0) {
					FD_SET(s[i].fd, &rf);
					if (s[i].fd > mx)
						mx = s[i].fd;
				}
			if (ls >= 0) {
				FD_SET(ls, &rf);
				if (ls > mx)
					mx = ls;
			}
		} else if (prompt) {
			FD_SET(s[owner].fd, &rf);
			if (s[owner].fd > mx)
				mx = s[owner].fd;
		}
		if (r >= 0 && !out.len) {
			FD_SET(r, &rf);
			if (r > mx)
				mx = r;
		}
		tv.tv_sec = 1;
		tv.tv_usec = 0;
		n = select(mx + 1, &rf, &wf, NULL, &tv);
		if (n < 0 && errno == EINTR)
			continue;
		if (n < 0)
			break;
		if (out.len) {
			int rc = n ? flush_reply(&out, s[owner].fd) : 0;
			if (!rc && monotonic_sec() - out.started < 2)
				continue;
			if (rc <= 0 || out.final) {
				release_client(s, owner);
				owner = out.final ? IDLE : DRAIN;
				if (prompt && owner == DRAIN && r >= 0)
					write_all(r, "\033", 1);
				prompt = 0;
			}
			out.len = out.sent = out.final = 0;
			continue;
		}
		if (owner != IDLE && monotonic_sec() - last > 30) {
			release_client(s, owner);
			if (prompt && r >= 0)
				write_all(r, "\033", 1);
			if (r >= 0)
				close(r);
			r = -1;
			owner = IDLE;
			prompt = 0;
			al = 0;
			continue;
		}
		if (n <= 0)
			continue;
		if (r >= 0 && FD_ISSET(r, &rf)) {
			n = read(r, out.data, sizeof(out.data));
			if (n < 0 && errno == EINTR)
				continue;
			if (n <= 0) {
				close(r);
				r = -1;
				if (owner >= 0) {
					memcpy(out.data, "\r\nERROR\r\n", 9);
					out.len = 9;
					out.final = 1;
					out.started = monotonic_sec();
				} else
					owner = IDLE;
				continue;
			}
			if (owner == IDLE) {
				urc_log(out.data, n);
				continue;
			}
			if (memmem(out.data, n, "+ECELLINFO", 10))
				urc_log(out.data, n);
			if (owner >= 0) {
				out.len = n;
				out.started = last = monotonic_sec();
			}
			/* Keep split terminators even for replies longer than acc. */
			if (al + n >= (int)sizeof(acc)) {
				memmove(acc, acc + al - 16, 16);
				al = 16;
			}
			memcpy(acc + al, out.data, n);
			al += n;
			acc[al] = 0;
			if (strstr(acc, "\n>")) {
				if (owner == DRAIN)
					write_all(r, "\033", 1);
				else
					prompt = 1;
				al = 0;
			} else if (final_result(acc)) {
				if (owner == DRAIN)
					owner = IDLE;
				else
					out.final = 1;
				al = 0;
			}
			continue;
		}
		if (owner == IDLE && ls >= 0 && FD_ISSET(ls, &rf)) {
			int c = accept4(ls, NULL, NULL, SOCK_NONBLOCK);

			if (c >= 0) {
				for (j = 1; j <= MAXCL && s[j].fd >= 0; j++)
					;
				if (j > MAXCL || c >= FD_SETSIZE) {
					close(c);
				} else {
					s[j].fd = c;
					s[j].pty = 0;
					s[j].il = 0;
				}
			}
		}
		for (i = 0; i <= MAXCL && (owner == IDLE || prompt); i++) {
			struct src *p = &s[i];

			if (p->fd < 0 || !FD_ISSET(p->fd, &rf))
				continue;
			if (owner >= 0 && owner != i)
				continue;
			n = read(p->fd, buf, sizeof(buf));
			if (n <= 0) {
				if (n < 0 && (errno == EAGAIN || errno == EINTR))
					continue;
				if (p->pty) {
					if (n < 0 && errno == EIO)
						usleep(100000);
					continue;
				}
				release_client(s, i);
				if (owner == i) {
					if (prompt && r >= 0)
						write_all(r, "\033", 1);
					owner = DRAIN;
					prompt = 0;
					last = monotonic_sec();
				}
				continue;
			}
			for (j = 0; j < n; j++) {
				char c = buf[j];

				if (p->il < (int)sizeof(p->in) - 1)
					p->in[p->il++] = c;
				if (c != '\r' && c != '\n' && c != 0x1a && c != 0x1b)
					continue;
				if (p->il == 1) {
					p->il = 0;
					continue;
				}
				if (c == '\n' && !prompt) {
					p->il = 0;
					continue;
				}
				if (r < 0)
					r = end_open(spath);
				if (p->pty && !prompt)
					tcflush(sl, TCIFLUSH);
				if (r < 0 || write_all(r, p->in, p->il) < 0) {
					if (r >= 0)
						close(r);
					r = -1;
					memcpy(out.data, "\r\nERROR\r\n", 9);
					out.len = 9;
					out.final = 1;
					out.started = monotonic_sec();
				}
				owner = i;
				if (c == 0x1a || c == 0x1b)
					prompt = 0;
				al = 0;
				last = monotonic_sec();
				p->il = 0;
				break;
			}
			if (owner >= 0)
				break;
		}
	}
	unlink(link);
	unlink(mux_path());
	return 1;
}

int main(int argc, char **argv)
{
	if (argc == 4 && !strcmp(argv[1], "-b"))
		return bridge(argv[2], argv[3]);
	if (argc < 3)
		return 2;
	return one_shot(argc, argv);
}
