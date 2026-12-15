/* SPDX-License-Identifier: GPL-3.0-only
 * Unprivileged, exact socket ownership check for the local VM trial. Never
 * return another application's connection list or inspect any packet data.
 */
#include <arpa/inet.h>
#include <libproc.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/proc_info.h>
#include <unistd.h>

static int belongs_to(int pid, int fd, int proto, struct in_addr src, uint16_t sport,
                      struct in_addr dest, uint16_t dport)
{
    struct socket_fdinfo info;
    if (proc_pidfdinfo(pid, fd, PROC_PIDFDSOCKETINFO, &info, sizeof(info)) != sizeof(info))
        return 0;
    const struct socket_info *s = &info.psi;
    if (s->soi_family != AF_INET || s->soi_protocol != proto) return 0;
    const struct in_sockinfo *ip;
    if (proto == IPPROTO_UDP && s->soi_kind == SOCKINFO_IN && s->soi_type == SOCK_DGRAM)
        ip = &s->soi_proto.pri_in;
    else if (proto == IPPROTO_TCP && s->soi_kind == SOCKINFO_TCP && s->soi_type == SOCK_STREAM)
        ip = &s->soi_proto.pri_tcp.tcpsi_ini;
    else
        return 0;
    return (ip->insi_vflag & INI_IPV4) && ip->insi_lport == htons(sport) &&
           ip->insi_fport == htons(dport) && ip->insi_laddr.ina_46.i46a_addr4.s_addr == src.s_addr &&
           ip->insi_faddr.ina_46.i46a_addr4.s_addr == dest.s_addr;
}

/* A descriptor is only a hint. Its process, addresses and ports are
 * revalidated on each call, including after a reconnect or a reused fd. */
int vm_socket_owner(int pid, const char *executable, int proto, const char *local,
                    uint16_t sport, const char *remote, uint16_t dport, int hint)
{
    struct proc_bsdinfo meta;
    char path[PROC_PIDPATHINFO_MAXSIZE];
    struct in_addr src, dst;
    if (pid < 1 || !sport || !dport || getuid() == 0 || geteuid() != getuid() ||
        !executable || !local || !remote || (proto != IPPROTO_UDP && proto != IPPROTO_TCP) ||
        inet_pton(AF_INET, local, &src) != 1 || inet_pton(AF_INET, remote, &dst) != 1 ||
        proc_pidinfo(pid, PROC_PIDTBSDINFO, 0, &meta, sizeof(meta)) != sizeof(meta) ||
        meta.pbi_uid != getuid() || meta.pbi_ruid != getuid() ||
        proc_pidpath(pid, path, sizeof(path)) <= 0 || strcmp(path, executable))
        return -1;
    if (hint >= 0 && belongs_to(pid, hint, proto, src, sport, dst, dport)) return hint;
    int len = proc_pidinfo(pid, PROC_PIDLISTFDS, 0, NULL, 0);
    if (len <= 0 || len > 4 * 1024 * 1024) return -1;
    len += (int)(32 * sizeof(struct proc_fdinfo));
    struct proc_fdinfo *fds = malloc((size_t)len);
    if (!fds) return -1;
    int got = proc_pidinfo(pid, PROC_PIDLISTFDS, 0, fds, len);
    int result = -1;
    if (got > 0 && got <= len) {
        for (size_t i = 0; i < (size_t)got / sizeof(*fds); i++) {
            if (fds[i].proc_fdtype == PROX_FDTYPE_SOCKET &&
                belongs_to(pid, fds[i].proc_fd, proto, src, sport, dst, dport)) {
                result = fds[i].proc_fd;
                break;
            }
        }
    }
    free(fds);
    return result;
}
