#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

int main(int argc, char **argv)
{
	const char proxy[] = "qmi-proxy";
	const socklen_t address_length = offsetof(struct sockaddr_un, sun_path) + sizeof(proxy);
	struct sockaddr_un address = { .sun_family = AF_UNIX };
	int fd;

	if (argc != 2)
		return 2;

	/* The leading NUL selects Linux's abstract socket namespace. */
	memcpy(address.sun_path + 1, proxy, sizeof(proxy) - 1);
	fd = socket(AF_UNIX, SOCK_STREAM, 0);
	if (fd < 0 || connect(fd, (struct sockaddr *)&address, address_length) < 0 ||
	    dup2(fd, STDIN_FILENO) < 0 || dup2(fd, STDOUT_FILENO) < 0) {
		perror("qmi-proxy");
		return 1;
	}
	if (fd > STDERR_FILENO)
		close(fd);

	execl("/usr/bin/ucode", "ucode", "/usr/share/5gmodem/hp-thermal.uc",
	      argv[1], proxy, (char *)NULL);
	perror("ucode");
	return 1;
}
