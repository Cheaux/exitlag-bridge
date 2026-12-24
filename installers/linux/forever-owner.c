/* Read-only per-connection ownership query in the game's Wine prefix.
 * Wine knows the Windows owner before its Linux fd is visible in WoW.
 * No streams are opened and no traffic or process data is printed.
 * SPDX-License-Identifier: GPL-3.0-only
 */
typedef unsigned long DWORD;
typedef unsigned short WCHAR;
typedef void *HANDLE;
#define IMPORT __declspec(dllimport)
IMPORT DWORD __stdcall GetExtendedTcpTable(void *, DWORD *, int, DWORD, int, DWORD);
IMPORT DWORD __stdcall GetEnvironmentVariableW(const WCHAR *, WCHAR *, DWORD);
IMPORT HANDLE __stdcall OpenProcess(DWORD, int, DWORD);
IMPORT int __stdcall QueryFullProcessImageNameW(HANDLE, DWORD, WCHAR *, DWORD *);
IMPORT int __stdcall CloseHandle(HANDLE);
IMPORT void __stdcall ExitProcess(DWORD);

struct tcp_row {
    DWORD state, local_address, local_port, remote_address, remote_port, pid;
};
_Static_assert(sizeof(struct tcp_row) == 24, "Expected the Windows TCP owner row layout");
static struct {
    DWORD count;
    struct tcp_row rows[8192];
} table;
static WCHAR expected[4096], image[4096];

static WCHAR lower(WCHAR c) {
    if (c == '/') return '\\';
    return c >= 'A' && c <= 'Z' ? c - 'A' + 'a' : c;
}

static int same_image(DWORD pid) {
    DWORD length = GetEnvironmentVariableW(L"BRIDGE_GAME_IMAGE", expected, 4096);
    if (!length || length >= 4096 || expected[1] != ':') return 0;
    HANDLE handle = OpenProcess(0x1000 /* PROCESS_QUERY_LIMITED_INFORMATION */, 0, pid);
    if (!handle) return 0;
    DWORD size = 4096;
    int ok = QueryFullProcessImageNameW(handle, 0, image, &size);
    CloseHandle(handle);
    if (!ok || size != length) return 0;
    for (DWORD i = 0; i < size; ++i) {
        if (lower(image[i]) != lower(expected[i])) return 0;
    }
    return 1;
}

static DWORD check_owner(void) {
    /* Hex of the IPv4 addresses and ports in network byte order. */
    WCHAR hex[25];
    unsigned char key[12];
    static const WCHAR digits[] = L"0123456789abcdef";
    if (GetEnvironmentVariableW(L"BRIDGE_GAME_TUPLE", hex, 25) != 24) return 1;
    for (int i = 0; i < 24; ++i) {
        unsigned int n = 0;
        while (n < 16 && hex[i] != digits[n]) ++n;
        if (n == 16) return 1;
        if (i % 2) key[i / 2] |= n;
        else key[i / 2] = n << 4;
    }
    if (key[10] != 0x0e || key[11] != 0x8c) return 1; /* TCP/3724 only */
    DWORD length = sizeof(table);
    if (GetExtendedTcpTable(&table, &length, 0, 2, 5 /* TCP_TABLE_OWNER_PID_ALL */, 0)
            || table.count > 8192 || length < 4 + table.count * sizeof(struct tcp_row)) return 2;
    DWORD owner = 0;
    for (DWORD i = 0; i < table.count; ++i) {
        const struct tcp_row *row = &table.rows[i];
        if (row->state != 5 || !row->pid) continue; /* ESTABLISHED */
        /* Each address is followed by the network-order port in a DWORD. */
        const unsigned char *src = (const unsigned char *)row + 4;
        const unsigned char *dst = (const unsigned char *)row + 12;
        int j = 0;
        while (j < 6 && src[j] == key[j] && dst[j] == key[j + 6]) ++j;
        if (j != 6) continue;
        if (owner && owner != row->pid) return 3;
        owner = row->pid;
    }
    if (!owner) return 4;
    return same_image(owner) ? 42 : 5;
}

void entry(void) {
    ExitProcess(check_owner());
}
