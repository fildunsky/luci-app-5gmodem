/* AW1000 Ultra, Linux 6.12. Use the existing MIPC ABI, never the USB AT path.
 * Fixed reads and explicit SMS/USSD operations. Share telstra-cli's lock and
 * bound the whole batch, including lock acquisition. No background daemon. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <unistd.h>

static const char *const metrics[] = {
    "AT+CGSN", "AT+CIMI", "AT+ICCID", "AT+CNUM", "AT+ECELL", "AT+CIREG?",
    "AT+EDMFAPP=6,4", "AT+EDMFAPP=6,9", "AT+EDMFAPP=6,10",
    "AT+C5GQOSRDP=1", "AT+C5GQOSRDP=2", NULL
};
static const char *const inbox[] = {"AT+CPMS?", "AT+CMGF?", "AT+CMGL=4,1", NULL};
static const char *const extra[] = {
    "AT+CCID", "AT+CPMS?", "AT+CMGF?", "AT+CUSD?", "AT+E5GOPT?",
    "AT+EMMCHLCK?", "AT+EDMFAPP=6,3", NULL
};

static int listed(const char *cmd, const char *const *list)
{
    while (*list) if (!strcmp(cmd, *list++)) return 1;
    return 0;
}

static int notices[2];
static void *(*get_value)(void *, uint16_t, uint16_t *);

static void on_indication(void *msg, void *unused)
{
    (void)unused;
    uint16_t len = 0;
    const char *p = get_value(msg, 0x8100, &len);
    if (!p || len > 2048) return;
    while (len && (*p == '\r' || *p == '\n')) { p++; len--; }
    if (len >= 6 && !memcmp(p, "+CUSD:", 6)) {
        ssize_t sent = write(notices[1], p, len);
        (void)sent;
    }
}

int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    char code[96], command[600], verify[40], expected[513], store[3];
    int mutation = !strcmp(argv[1], "delete") || !strcmp(argv[1], "markread");
    int send = !strcmp(argv[1], "send");
    const char *submit[] = {"AT+CMGF?", verify, command, NULL};
    const char *change[] = {"AT+CPMS?", "AT+CMGF?", verify, command, NULL};
    int ussd = !strcmp(argv[1], "ussd");
    const char *one[] = {argv[1], NULL};
    const char *const *batch = one;
    if (mutation) {
        char line[550], extra_char;
        unsigned slot;
        if (!fgets(line, sizeof(line), stdin) || !strchr(line, '\n') ||
            sscanf(line, "%2[A-Z] %5u %512[0-9A-Fa-f]%c", store, &slot, expected, &extra_char) != 4 ||
            extra_char != '\n' || strlen(store) != 2 || !slot || slot > 65535 ||
            strlen(expected) < 28 || strlen(expected)%2) return 2;
        snprintf(verify, sizeof(verify), "AT+CMGR=%u,1", slot);
        snprintf(command, sizeof(command), "AT+%s=%u", argv[1][0]=='d' ? "CMGD" : "CMGR", slot);
        batch = change;
    } else if (send) {
        char hex[360];
        if (!fgets(hex, sizeof(hex), stdin) || !strchr(hex, '\n')) return 2;
        hex[strcspn(hex, "\n")] = 0;
        size_t n = strlen(hex);
        if (n < 24 || n%2 || strncmp(hex, "001100", 6) || hex[strspn(hex, "0123456789ABCDEF")]) return 2;
        snprintf(verify, sizeof(verify), "AT+CMGS=%zu", n/2-1);
        snprintf(command, sizeof(command), "%s\032", hex);
        batch = submit;
    } else if (ussd) {
        if (!fgets(code, sizeof(code), stdin) || !strchr(code, '\n')) return 2;
        code[strcspn(code, "\n")] = 0;
        if (!*code || code[strspn(code, "*#0123456789")]) return 2;
        snprintf(command, sizeof(command), "AT+CUSD=1,\"%s\",15", code);
        one[0] = command;
    } else if (!strcmp(argv[1], "cancel")) one[0] = "AT+CUSD=2";
    else if (!strcmp(argv[1], "metrics")) batch = metrics;
    else if (!strcmp(argv[1], "inbox")) batch = inbox;
    else if (!listed(argv[1], metrics) && !listed(argv[1], extra)) return 3;

    alarm(ussd || send ? 24 : batch == metrics ? 4 : 9);
    int lock = open("/tmp/telstra/cli.lock", O_RDWR | O_CREAT | O_NOFOLLOW, 0600);
    if (lock < 0 || flock(lock, LOCK_EX | (batch == metrics || ussd || send ? LOCK_NB : 0))) return 75;
    void *lib = dlopen("/opt/telstra/lib/libmipc_msg.so", RTLD_NOW);
    if (!lib) return 4;
#define LOAD(type, name, args) type (*name)args = dlsym(lib, #name); if (!name) return 4
    LOAD(int, mipc_init, (const char *));
    LOAD(void, mipc_deinit, (void));
    LOAD(void *, mipc_msg_init, (uint16_t, uint8_t));
    LOAD(int, mipc_msg_add_tlv, (void *, uint16_t, uint16_t, const void *));
    LOAD(void, mipc_msg_set_timeout_once, (uint32_t));
    LOAD(void *, mipc_msg_sync_timeout, (void *));
    LOAD(void *, mipc_msg_get_val_ptr, (void *, uint16_t, uint16_t *));
    LOAD(void, mipc_msg_deinit, (void *));
    if (mipc_init("mipc_wan_cli")) return 5;
    if (ussd) {
        LOAD(int, mipc_msg_register_ind_api, (int, int, void (*)(void *, void *), void *, int));
        get_value = mipc_msg_get_val_ptr;
        if (pipe(notices) || fcntl(notices[1], F_SETFL, O_NONBLOCK) < 0) return 8;
        mipc_msg_register_ind_api(0x10, 0x4001, on_indication, NULL, 0);
        mipc_msg_register_ind_api(0x20, 0x4001, on_indication, NULL, 0);
    }
    int rc = 0, submitting = 0;
    for (int i = 0; batch[i]; i++) {
        const char *cmd = batch[i];
        void *req = mipc_msg_init(3, 0x10);
        if (!req) { rc = 6; break; }
        if (send && i == 1) submitting = 1;
        mipc_msg_add_tlv(req, 0x8100, strlen(cmd) + (send && i == 2), cmd);
        mipc_msg_set_timeout_once(batch == metrics ? 650 : send && i == 2 ? 11000 : 3500);
        void *reply = mipc_msg_sync_timeout(req);
        if (reply) {
            uint16_t len = 0;
            const char *data = mipc_msg_get_val_ptr(reply, 0x8100, &len);
            uint16_t size = 0;
            const unsigned char *result = mipc_msg_get_val_ptr(reply, 0, &size);
            int rejected = 0;
            if (result) for (unsigned j = 0; j < size; j++) rejected |= result[j];
            if (rejected && (batch == one || mutation || send)) rc = 8;
            else if (data && len) {
                if (!mutation && !send && batch != one) printf("### %s\n", cmd);
                while (len && !data[len-1]) len--;
                if (mutation || send) {
                    // Do not leak raw messages via stdout. Refuse a stale slot or a changed store.
                    char line[1024], key[32], *p, *end;
                    if (!len || len >= sizeof(line) || memchr(data, 0, len)) rc = 9;
                    else {
                        memcpy(line, data, len);
                        line[len] = 0;
                        p = line + strspn(line, "\r\n");
                        end = line + len;
                        while (end > p && (end[-1]=='\r' || end[-1]=='\n')) *--end = 0;
                        if (send && i == 1) {
                            if (strcmp(p,"> ") && strcmp(p,">")) rc = 9;
                        } else if (strcmp(p,"OK") && (end-p < 3 || strcmp(end-3,"\nOK"))) rc = 9;
                        if (send) {
                            if (i == 0 && strncmp(p, "+CMGF: 0", 8)) rc = 9;
                            if (i == 2 && strncmp(p, "+CMGS:", 6)) rc = 9;
                        } else if (i == 0) {
                            snprintf(key, sizeof(key), "+CPMS: \"%s\",", store);
                            if (strncmp(p, key, strlen(key))) rc = 9;
                        } else if (i == 1) {
                            if (strncmp(p, "+CMGF: 0", 8) || !strchr("\r\n",p[8])) rc = 9;
                        } else if (i == 2 || argv[1][0] == 'm') {
                            if (strncmp(p,"+CMGR: 0,",9) && strncmp(p,"+CMGR: 1,",9)) rc = 9;
                            p += strcspn(p,"\r\n");
                            p += strspn(p,"\r\n");
                            if (strcspn(p,"\r\n") != strlen(expected) || strncmp(p,expected,strlen(expected))) rc = 9;
                        } else if (strcmp(p,"OK")) rc = 9;
                    }
                } else {
                    fwrite(data, 1, len, stdout);
                    putchar('\n');
                }
                if (ussd && len >= 2 && len < 32 && memmem(data, len, "OK", 2) && !memchr(data, '+', len)) {
                    struct pollfd fd = { .fd = notices[0], .events = POLLIN };
                    char buf[2048];
                    if (poll(&fd, 1, 15000) > 0) {
                        ssize_t n = read(fd.fd, buf, sizeof(buf));
                        if (n > 0) fwrite(buf, 1, n, stdout);
                    }
                }
            } else rc = 7;
            mipc_msg_deinit(reply);
        } else rc = 7;
        mipc_msg_deinit(req);
        if (rc) {
            // Missing optional data should not discard earlier validated blocks.
            if (batch == metrics && i > 0) rc = 0;
            break;
        }
    }
    if (rc && submitting) {
        // Never repeat a submission. Leave the modem out of the SMS editor.
        void *req = mipc_msg_init(3, 0x10);
        if (req) {
            mipc_msg_add_tlv(req, 0x8100, 2, "\033");
            mipc_msg_set_timeout_once(1500);
            void *reply = mipc_msg_sync_timeout(req);
            if (reply) mipc_msg_deinit(reply);
            mipc_msg_deinit(req);
        }
    }
    mipc_deinit();
    return rc;
}
