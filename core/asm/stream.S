/* Copies that go around the cache.
 *
 *   uint64_t ti_x86_stream(const uint8_t *src, uint8_t *dst, uint64_t bytes);
 *
 * An ordinary store first reads the line it writes. When the output is larger than the last cache, that
 * read is a third to a half of the traffic. An unaligned `dst` gets ordinary stores.
 */
#include "abi.inc"
#if defined(__x86_64__)

KERNEL ti_x86_stream
    ENTER
    mov rcx, rdx
    test sil, 31
    jnz 3f
    sub rdx, 128
    jb 2f
    .p2align 5
1:
    vmovdqu ymm0, [rdi]
    vmovdqu ymm1, [rdi + 32]
    vmovdqu ymm2, [rdi + 64]
    vmovdqu ymm3, [rdi + 96]
    vmovntdq [rsi], ymm0
    vmovntdq [rsi + 32], ymm1
    vmovntdq [rsi + 64], ymm2
    vmovntdq [rsi + 96], ymm3
    add rdi, 128
    add rsi, 128
    sub rdx, 128
    jae 1b
2:
    sfence
    lea rcx, [rdx + 128]
3:
    xchg rdi, rsi
    rep movsb
    LEAVE_KERNEL

#else
NOT_HERE ti_x86_stream
#endif
