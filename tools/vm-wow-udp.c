/* SPDX-License-Identifier: GPL-3.0-only
 * Optional Linux endpoint for the private Mac-to-VM experiment. One verified
 * game peer, no listener. stdin/stdout are an existing private SSH channel.
 * Only the original peer can return data on the connected UDP socket.
 */
#include <arpa/inet.h>
#include <errno.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

#define WOW_PORT 29503
#define DATAGRAM_MAX 65507

static bool transfer(int fd, void *buf, size_t size, bool output)
{
    uint8_t *at = buf;
    while (size) {
        ssize_t n = output ? write(fd, at, size) : read(fd, at, size);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) return false;
        size -= (size_t)n;
        at += n;
    }
    return true;
}

int main(int argc, char **argv)
{
    if (argc != 2 || getuid() < 1000 || getuid() != geteuid() || isatty(0) || isatty(1))
        return 2;
    struct sockaddr_in dst = { .sin_family = AF_INET, .sin_port = htons(WOW_PORT) };
    if (inet_pton(AF_INET, argv[1], &dst.sin_addr) != 1) return 2;
    uint32_t addr = ntohl(dst.sin_addr.s_addr);
    unsigned int a = addr >> 24, b = (addr >> 16) & 255;
    if (!a || a == 10 || a == 127 || a >= 224 ||
        (a == 169 && b == 254) || (a == 100 && b >= 64 && b <= 127) ||
        (a == 172 && b >= 16 && b <= 31) || (a == 192 && b == 168))
        return 2;
    int fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    if (fd < 0 || connect(fd, (struct sockaddr *)&dst, sizeof(dst)) != 0) return 3;
    struct pollfd p[2] = {{ STDIN_FILENO, POLLIN, 0 }, { fd, POLLIN, 0 }};
    uint8_t frame[2 + DATAGRAM_MAX];
    if (!transfer(STDOUT_FILENO, (void *)"WUD1", 4, true)) return 4;
    for (;;) {
        int ready = poll(p, 2, -1);
        if (ready < 0 && errno == EINTR) continue;
        if (ready <= 0) return 5;
        if (p[0].revents & POLLIN) {
            uint16_t size;
            if (!transfer(STDIN_FILENO, &size, sizeof(size), false)) break;
            size = ntohs(size);
            if (size > DATAGRAM_MAX || !transfer(STDIN_FILENO, frame, size, false)) return 6;
            if (send(fd, frame, size, 0) != size) return 7;
        } else if (p[0].revents) {
            break;
        }
        if (p[1].revents & POLLIN) {
            ssize_t bytes = recv(fd, frame + 2, DATAGRAM_MAX, 0);
            if (bytes < 0) return 8;
            uint16_t size = htons((uint16_t)bytes);
            memcpy(frame, &size, 2);
            if (!transfer(STDOUT_FILENO, frame, 2 + (size_t)bytes, true)) break;
        } else if (p[1].revents) {
            return 9;
        }
    }
    close(fd);
    return 0;
}
