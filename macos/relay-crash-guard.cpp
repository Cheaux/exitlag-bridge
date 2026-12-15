// SPDX-License-Identifier: GPL-3.0-only
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

namespace {
// 5.23.3's x64 relay DLL can complete a send with an empty socket reference.
// Match the image and the observed callback, caller, and return sequence.
constexpr DWORD image_timestamp = 0x6a69f137;
constexpr DWORD image_size = 0x3ab000;
constexpr DWORD image_checksum = 0x3af1c4;
constexpr DWORD send_completion = 0x3f5a0;
constexpr DWORD null_socket_access = 0x3f5b4;
constexpr DWORD completion_return = 0x3f718;
constexpr DWORD caller_return = 0x404e9;
constexpr DWORD caller_stack_offset = 0xe8;
constexpr ULONG_PTR socket_field_offset = 0x150;

ULONG_PTR image_base;
PVOID handler;
unsigned int recovered;

template <unsigned int size>
bool matches(const BYTE *address, const BYTE (&expected)[size])
{
    for (unsigned int index = 0; index < size; ++index)
        if (address[index] != expected[index]) return false;
    return true;
}

LONG WINAPI finish_cancelled_send(EXCEPTION_POINTERS *exception)
{
    const EXCEPTION_RECORD &record = *exception->ExceptionRecord;
    CONTEXT &cpu = *exception->ContextRecord;
    if (record.ExceptionCode != EXCEPTION_ACCESS_VIOLATION || record.ExceptionFlags ||
        record.NumberParameters != 2 || record.ExceptionInformation[0] != 0 ||
        record.ExceptionInformation[1] != socket_field_offset ||
        reinterpret_cast<ULONG_PTR>(record.ExceptionAddress) != image_base + null_socket_access ||
        cpu.Rip != image_base + null_socket_access || cpu.Rcx || cpu.Rbx)
        return EXCEPTION_CONTINUE_SEARCH;

    const auto return_address = reinterpret_cast<const ULONG_PTR *>(cpu.Rsp + caller_stack_offset);
    if (*return_address != image_base + caller_return) return EXCEPTION_CONTINUE_SEARCH;
    // The callback has only entered its stack frame. Let its own epilogue
    // unwind the frame and return to the caller, which still releases the work.
    cpu.Rip = image_base + completion_return;
    __atomic_fetch_add(&recovered, 1u, __ATOMIC_RELAXED);
    return EXCEPTION_CONTINUE_EXECUTION;
}
}

extern "C" void mac_install_relay_guard()
{
    using Address = const BYTE *;
    HMODULE module = GetModuleHandleW(L"libexitlag.dll");
    Address base = reinterpret_cast<Address>(module);
    if (!base) return;
    const auto &dos = *reinterpret_cast<const IMAGE_DOS_HEADER *>(base);
    if (dos.e_magic != IMAGE_DOS_SIGNATURE || dos.e_lfanew < sizeof(dos) || dos.e_lfanew > 4096)
        return;
    const auto &nt = *reinterpret_cast<const IMAGE_NT_HEADERS64 *>(base + dos.e_lfanew);
    if (nt.Signature != IMAGE_NT_SIGNATURE || nt.FileHeader.Machine != IMAGE_FILE_MACHINE_AMD64 ||
        nt.FileHeader.TimeDateStamp != image_timestamp || nt.OptionalHeader.SizeOfImage != image_size ||
        nt.OptionalHeader.CheckSum != image_checksum)
        return;

    constexpr char symbol[] = "?on_packet_sent@BridgePoolSocket@libexitlag@@AEAAXAEBV?$shared_ptr@VOutboundPacket@libexitlag@@@std@@AEBVerror_code@system@boost@@_K@Z";
    constexpr BYTE frame[] = {0x40, 0x53, 0x48, 0x81, 0xec, 0xe0, 0x00, 0x00, 0x00};
    constexpr BYTE access[] = {0x80, 0xa1, 0x50, 0x01, 0x00, 0x00, 0xbf};
    constexpr BYTE caller[] = {0x48, 0x8b, 0x4d, 0xbf, 0xff, 0x55, 0xa7, 0xeb, 0x0e};
    constexpr BYTE epilogue[] = {0x48, 0x81, 0xc4, 0xe0, 0x00, 0x00, 0x00, 0x5b, 0xc3};
    if (reinterpret_cast<Address>(GetProcAddress(module, symbol)) != base + send_completion ||
        !matches(base + send_completion, frame) || !matches(base + null_socket_access, access) ||
        !matches(base + caller_return - 7, caller) || !matches(base + completion_return, epilogue))
        return;

    image_base = reinterpret_cast<ULONG_PTR>(base);
    handler = AddVectoredExceptionHandler(1, finish_cancelled_send);
}

extern "C" void mac_remove_relay_guard()
{
    if (handler) RemoveVectoredExceptionHandler(handler);
}

extern "C" bool mac_relay_guard_active() { return handler != nullptr; }

extern "C" unsigned int mac_take_recovered_sends()
{
    return __atomic_exchange_n(&recovered, 0u, __ATOMIC_RELAXED);
}
