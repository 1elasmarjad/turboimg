/* A 16x16 transpose of bytes.
 *
 *   uint64_t ti_x86_turn16(const uint8_t *src, uint64_t stride, uint64_t gap, uint8_t *dst,
 *                          uint64_t dst_stride, uint64_t dst_gap);
 *
 * Rows 0-7 start `stride` bytes apart, and row 8 + i lies `gap` bytes after row i; the same for `dst`.
 * Each vector holds a row from both halves. Zipping vector i with vector i + 4 three times over brings
 * each column together, two to a vector.
 */
#include "abi.inc"
#if defined(__x86_64__)

/* Zips a0-a7 (in pairs i, i + 4) into b0-b7. */
.macro ZIP a0, a1, a2, a3, a4, a5, a6, a7, b0, b1, b2, b3, b4, b5, b6, b7
    vpunpcklbw ymm\b0, ymm\a0, ymm\a4
    vpunpckhbw ymm\b1, ymm\a0, ymm\a4
    vpunpcklbw ymm\b2, ymm\a1, ymm\a5
    vpunpckhbw ymm\b3, ymm\a1, ymm\a5
    vpunpcklbw ymm\b4, ymm\a2, ymm\a6
    vpunpckhbw ymm\b5, ymm\a2, ymm\a6
    vpunpcklbw ymm\b6, ymm\a3, ymm\a7
    vpunpckhbw ymm\b7, ymm\a3, ymm\a7
.endm

/* Vector r has column 2r in its low half: rows 0-7 in the first eight bytes, 8-15 in the next. */
.macro PUT r, to, high
    vpermq ymm\r, ymm\r, 0xd8
    vmovdqu [\to], xmm\r
    vextracti128 [\high], ymm\r, 1
.endm

KERNEL ti_x86_turn16
    ENTER
    lea rax, [rsi + rsi * 2]
    lea r10, [rdi + rdx]
    vmovdqu xmm0, [rdi]
    vmovdqu xmm1, [rdi + rsi]
    vmovdqu xmm2, [rdi + rsi * 2]
    vmovdqu xmm3, [rdi + rax]
    lea rdi, [rdi + rsi * 4]
    vinserti128 ymm0, ymm0, [r10], 1
    vinserti128 ymm1, ymm1, [r10 + rsi], 1
    vinserti128 ymm2, ymm2, [r10 + rsi * 2], 1
    vinserti128 ymm3, ymm3, [r10 + rax], 1
    lea r10, [r10 + rsi * 4]
    vmovdqu xmm4, [rdi]
    vmovdqu xmm5, [rdi + rsi]
    vmovdqu xmm6, [rdi + rsi * 2]
    vmovdqu xmm7, [rdi + rax]
    vinserti128 ymm4, ymm4, [r10], 1
    vinserti128 ymm5, ymm5, [r10 + rsi], 1
    vinserti128 ymm6, ymm6, [r10 + rsi * 2], 1
    vinserti128 ymm7, ymm7, [r10 + rax], 1
    ZIP 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15
    ZIP 8, 9, 10, 11, 12, 13, 14, 15, 0, 1, 2, 3, 4, 5, 6, 7
    ZIP 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15
    lea r11, [rcx + r9]
    lea rax, [r8 + r8 * 2]
    lea rdi, [rcx + r8 * 4]
    lea r10, [r11 + r8 * 4]
    PUT 8, rcx, rcx+r8
    PUT 9, rcx+r8*2, rcx+rax
    PUT 10, rdi, rdi+r8
    PUT 11, rdi+r8*2, rdi+rax
    PUT 12, r11, r11+r8
    PUT 13, r11+r8*2, r11+rax
    PUT 14, r10, r10+r8
    PUT 15, r10+r8*2, r10+rax
    LEAVE_KERNEL

#else
NOT_HERE ti_x86_turn16
#endif
