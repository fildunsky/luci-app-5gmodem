#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

int main(int argc, char **argv)
{
	const int mbim = argc == 4 && !strcmp(argv[2], "mbim-proxy");
	const char *proxy = mbim ? "mbim-proxy" : "qmi-proxy";
	const socklen_t address_length = offsetof(struct sockaddr_un, sun_path) + 1 + strlen(proxy);
	struct sockaddr_un address = { .sun_family = AF_UNIX };
	int fd;

	if (argc != 2 && !mbim)
		return 2;

	/* The leading NUL selects Linux's abstract socket namespace. */
	memcpy(address.sun_path + 1, proxy, strlen(proxy));
	fd = socket(AF_UNIX, SOCK_STREAM, 0);
	if (fd < 0 || connect(fd, (struct sockaddr *)&address, address_length) < 0 ||
	    dup2(fd, STDIN_FILENO) < 0 || dup2(fd, STDOUT_FILENO) < 0) {
		perror(proxy);
		return 1;
	}
	if (fd > STDERR_FILENO)
		close(fd);
	if (mbim)
		alarm(8);

	execl("/usr/bin/ucode", "ucode", "/usr/share/5gmodem/hp-thermal.uc",
	      argv[1], proxy, mbim ? argv[3] : (char *)NULL, (char *)NULL);
	perror("ucode");
	return 1;
}
