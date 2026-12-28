/* The few symbols a DLL needs from MSVC's startup library, so that building on Windows takes only
   LLVM: no Visual Studio, no Windows SDK. Everything else comes from ucrtbase.dll and kernel32.dll,
   which Windows 10 and 11 include. */
#include <stddef.h>
#include <stdint.h>

int _fltused = 0x9875;

int _DllMainCRTStartup(void *module, unsigned reason, void *reserved) {
    (void)module, (void)reason, (void)reserved;
    return 1;
}

/* Thread-local storage: the linker gathers .tls$* and the loader reads this directory. */
unsigned _tls_index = 0;
#pragma section(".tls", long, read, write)
#pragma section(".tls$ZZZ", long, read, write)
#pragma section(".CRT$XLA", long, read)
#pragma section(".CRT$XLZ", long, read)
#pragma section(".rdata$T", long, read)
__declspec(allocate(".tls")) char _tls_start = 0;
__declspec(allocate(".tls$ZZZ")) char _tls_end = 0;
__declspec(allocate(".CRT$XLA")) uintptr_t __xl_a = 0;
__declspec(allocate(".CRT$XLZ")) uintptr_t __xl_z = 0;
struct tls_directory {
    uintptr_t start, end, index, callbacks;
    uint32_t zero_fill, characteristics;
};
extern const struct tls_directory _tls_used;
__declspec(allocate(".rdata$T")) const struct tls_directory _tls_used = {
    (uintptr_t)&_tls_start, (uintptr_t)&_tls_end, (uintptr_t)&_tls_index, (uintptr_t)(&__xl_a + 1), 0, 0};

/* Touches each page of a large stack frame in order, so the guard page always moves down. */
__attribute__((naked)) void __chkstk(void) {
    __asm__("pushq %rcx\n"
            "pushq %rax\n"
            "cmpq $0x1000, %rax\n"
            "leaq 24(%rsp), %rcx\n"
            "jb 2f\n"
            "1:\n"
            "subq $0x1000, %rcx\n"
            "testq %rcx, (%rcx)\n"
            "subq $0x1000, %rax\n"
            "cmpq $0x1000, %rax\n"
            "ja 1b\n"
            "2:\n"
            "subq %rax, %rcx\n"
            "testq %rcx, (%rcx)\n"
            "popq %rax\n"
            "popq %rcx\n"
            "retq\n");
}

/* The headers define these inline in terms of what ucrtbase.dll exports. */
#include <stdarg.h>
__declspec(dllimport) int __stdio_common_vsprintf(uint64_t, char *, size_t, const char *, void *, va_list);
__declspec(dllimport) int __stdio_common_vfprintf(uint64_t, void *, const char *, void *, va_list);
__declspec(dllimport) void *__acrt_iob_func(unsigned);

int snprintf(char *out, size_t n, const char *format, ...) {
    va_list args;
    va_start(args, format);
    int r = __stdio_common_vsprintf(2 /* C99 return value */, out, n, format, 0, args);
    va_end(args);
    return r < 0 ? -1 : r;
}

int printf(const char *format, ...) {
    va_list args;
    va_start(args, format);
    int r = __stdio_common_vfprintf(0, __acrt_iob_func(1), format, 0, args);
    va_end(args);
    return r;
}

/* Must be a jump: setjmp records its caller's frame. */
__attribute__((naked)) int _setjmp(void *buffer, void *frame) {
    __asm__("jmpq *__imp___intrinsic_setjmp(%rip)");
}
