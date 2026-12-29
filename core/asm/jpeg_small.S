/* Inverse DCTs that give a block at half and at quarter size, two blocks at a time: one in each half of
 * every register.
 *
 *   uint64_t ti_x86_idct_half(const int16_t *blks, const uint64_t *from, const uint64_t *at,
 *                             const uint64_t *stride, uint64_t pairs, uint8_t *dst);
 *   uint64_t ti_x86_idct_quarter(the same);
 *
 * The arguments are those of ti_x86_idct_full. The Blood twins are `idct4` and `idct2`, with 32-bit sums of
 * 16-bit products and clamping between the passes, as in libjpeg-turbo's SSE2 code. `half` differs from its
 * twin for blocks with values in the first row alone that a 16-bit shift by two would wrap.
 */
#include "abi.inc"
#if defined(__x86_64__)

#ifdef _WIN32
    .section .rdata, "dr"
#elif defined(__APPLE__)
    .section __TEXT,__const
#else
    .section .rodata
#endif
    .p2align 5
H_BEND:   PAIR 15137, -6270
H_OUT_A:  PAIR 20995, 7373
H_OUT_B:  PAIR -4926, -4176
H_IN_A:   PAIR 8697, -17799
H_IN_B:   PAIR 11893, -1730
Q_A:      PAIR 29692, -10426
Q_B:      PAIR 6967, -5906
Q_AB:     .rept 4
          .short 29692, -10426, 6967, -5906
          .endr
ROUND12:  .rept 8
          .long 2048
          .endr
ROUND19:  .rept 8
          .long 262144
          .endr
ROUND13:  .rept 8
          .long 4096
          .endr
ROUND20:  .rept 8
          .long 524288
          .endr
FLIP:     .rept 32
          .byte 128
          .endr
/* A 4x4 square of bytes, turned. */
TURN4:    .rept 2
          .byte 0, 4, 8, 12, 1, 5, 9, 13, 2, 6, 10, 14, 3, 7, 11, 15
          .endr
/* Words 1, 3, 5, 7 first. */
ODDS:     .rept 2
          .byte 2, 3, 6, 7, 10, 11, 14, 15, 2, 3, 6, 7, 10, 11, 14, 15
          .endr

/* From e = v0 << 14, rounded, and the pairs b = (v2, v6), p = (v1, v3), q = (v5, v7): the four outputs.
 * All inputs are lost, and t. */
.macro FOUR e, b, p, q, o0, o1, o2, o3, t, shift
    vpmaddwd \b, \b, [rip + H_BEND]
    vpmaddwd \t, \p, [rip + H_OUT_A]
    vpmaddwd \o0, \q, [rip + H_OUT_B]
    vpaddd \t, \t, \o0
    vpmaddwd \p, \p, [rip + H_IN_A]
    vpmaddwd \q, \q, [rip + H_IN_B]
    vpaddd \p, \p, \q
    vpaddd \q, \e, \b
    vpsubd \e, \e, \b
    vpaddd \o0, \q, \t
    vpsubd \o3, \q, \t
    vpaddd \o1, \e, \p
    vpsubd \o2, \e, \p
    vpsrad \o0, \o0, \shift
    vpsrad \o1, \o1, \shift
    vpsrad \o2, \o2, \shift
    vpsrad \o3, \o3, \shift
.endm

/* The next pair: block addresses in rax and r10. */
.macro BLOCKS
    mov rax, [rsi]
    mov r10, [rsi + 8]
    lea rax, [rdi + rax * 2]
    lea r10, [rdi + r10 * 2]
.endm
.macro ROW reg, r
    vmovdqu xmm\reg, [rax + 16 * \r]
    vinserti128 ymm\reg, ymm\reg, [r10 + 16 * \r], 1
.endm
.macro NEXT_PAIR
    add rsi, 16
    add rdx, 16
    add rcx, 16
    dec r8
.endm

KERNEL ti_x86_idct_half
    ENTER
    test r8, r8
    jz 2f
    .p2align 5
1:
    BLOCKS
    ROW 0, 0
    ROW 1, 1
    ROW 2, 2
    ROW 3, 3
    ROW 5, 5
    ROW 6, 6
    ROW 7, 7
    vpxor xmm15, xmm15, xmm15
    /* Columns 0-3 of every row, then 4-7. */
    vpunpckhwd ymm8, ymm15, ymm0
    vpunpcklwd ymm0, ymm15, ymm0
    vpsrad ymm8, ymm8, 2
    vpsrad ymm0, ymm0, 2
    vpaddd ymm8, ymm8, [rip + ROUND12]
    vpaddd ymm0, ymm0, [rip + ROUND12]
    vpunpckhwd ymm9, ymm2, ymm6
    vpunpcklwd ymm2, ymm2, ymm6
    vpunpckhwd ymm10, ymm1, ymm3
    vpunpcklwd ymm1, ymm1, ymm3
    vpunpckhwd ymm11, ymm5, ymm7
    vpunpcklwd ymm5, ymm5, ymm7
    FOUR ymm0, ymm2, ymm1, ymm5, ymm3, ymm4, ymm6, ymm7, ymm12, 12
    FOUR ymm8, ymm9, ymm10, ymm11, ymm0, ymm1, ymm2, ymm5, ymm12, 12
    vpackssdw ymm3, ymm3, ymm0
    vpackssdw ymm4, ymm4, ymm1
    vpackssdw ymm6, ymm6, ymm2
    vpackssdw ymm7, ymm7, ymm5
    /* Turned: ymm8 has columns 0 and 1, ymm9 2 and 3, ymm10 4 and 5, ymm11 6 and 7. */
    vpunpcklwd ymm0, ymm3, ymm4
    vpunpckhwd ymm1, ymm3, ymm4
    vpunpcklwd ymm2, ymm6, ymm7
    vpunpckhwd ymm5, ymm6, ymm7
    vpunpckldq ymm8, ymm0, ymm2
    vpunpckhdq ymm9, ymm0, ymm2
    vpunpckldq ymm10, ymm1, ymm5
    vpunpckhdq ymm11, ymm1, ymm5
    vpunpcklwd ymm0, ymm15, ymm8
    vpsrad ymm0, ymm0, 2
    vpaddd ymm0, ymm0, [rip + ROUND19]
    vpunpcklwd ymm2, ymm9, ymm11
    vpunpckhwd ymm1, ymm8, ymm9
    vpunpckhwd ymm5, ymm10, ymm11
    FOUR ymm0, ymm2, ymm1, ymm5, ymm3, ymm4, ymm6, ymm7, ymm12, 19
    vpackssdw ymm3, ymm3, ymm4
    vpackssdw ymm6, ymm6, ymm7
    vpacksswb ymm3, ymm3, ymm6
    vpxor ymm3, ymm3, [rip + FLIP]
    vpshufb ymm3, ymm3, [rip + TURN4]
    vextracti128 xmm4, ymm3, 1
    mov rax, [rdx]
    add rax, r9
    mov r10, [rcx]
    vmovd dword ptr [rax], xmm3
    vpextrd dword ptr [rax + r10], xmm3, 1
    lea rax, [rax + r10 * 2]
    vpextrd dword ptr [rax], xmm3, 2
    vpextrd dword ptr [rax + r10], xmm3, 3
    mov rax, [rdx + 8]
    add rax, r9
    mov r10, [rcx + 8]
    vmovd dword ptr [rax], xmm4
    vpextrd dword ptr [rax + r10], xmm4, 1
    lea rax, [rax + r10 * 2]
    vpextrd dword ptr [rax], xmm4, 2
    vpextrd dword ptr [rax + r10], xmm4, 3
    NEXT_PAIR
    jnz 1b
2:
    LEAVE_KERNEL

KERNEL ti_x86_idct_quarter
    ENTER
    test r8, r8
    jz 2f
    .p2align 5
1:
    BLOCKS
    ROW 0, 0
    ROW 1, 1
    ROW 3, 3
    ROW 5, 5
    ROW 7, 7
    vpxor xmm15, xmm15, xmm15
    vpunpckhwd ymm8, ymm15, ymm0
    vpunpcklwd ymm0, ymm15, ymm0
    vpsrad ymm8, ymm8, 1
    vpsrad ymm0, ymm0, 1
    vpaddd ymm8, ymm8, [rip + ROUND13]
    vpaddd ymm0, ymm0, [rip + ROUND13]
    vpunpckhwd ymm9, ymm1, ymm3
    vpunpcklwd ymm1, ymm1, ymm3
    vpunpckhwd ymm10, ymm5, ymm7
    vpunpcklwd ymm5, ymm5, ymm7
    vpmaddwd ymm9, ymm9, [rip + Q_A]
    vpmaddwd ymm1, ymm1, [rip + Q_A]
    vpmaddwd ymm10, ymm10, [rip + Q_B]
    vpmaddwd ymm5, ymm5, [rip + Q_B]
    vpaddd ymm9, ymm9, ymm10
    vpaddd ymm1, ymm1, ymm5
    /* Upper and lower output rows: columns 0-3 in ymm2 and ymm3, 4-7 in ymm4 and ymm5. */
    vpaddd ymm2, ymm0, ymm1
    vpsubd ymm3, ymm0, ymm1
    vpaddd ymm4, ymm8, ymm9
    vpsubd ymm5, ymm8, ymm9
    vpsrad ymm2, ymm2, 13
    vpsrad ymm3, ymm3, 13
    vpsrad ymm4, ymm4, 13
    vpsrad ymm5, ymm5, 13
    /* Column 0 stays in 32 bits, the odd ones are clamped to 16. */
    vpunpckldq ymm0, ymm2, ymm3
    vpslld ymm0, ymm0, 15
    vpaddd ymm0, ymm0, [rip + ROUND20]
    vpackssdw ymm2, ymm2, ymm4
    vpackssdw ymm3, ymm3, ymm5
    vpshufb ymm2, ymm2, [rip + ODDS]
    vpshufb ymm3, ymm3, [rip + ODDS]
    vpunpcklqdq ymm2, ymm2, ymm3
    vpmaddwd ymm2, ymm2, [rip + Q_AB]
    vphaddd ymm2, ymm2, ymm2
    vpaddd ymm1, ymm0, ymm2
    vpsubd ymm3, ymm0, ymm2
    vpunpckldq ymm1, ymm1, ymm3
    vpsrad ymm1, ymm1, 20
    vpackssdw ymm1, ymm1, ymm1
    vpacksswb ymm1, ymm1, ymm1
    vpxor ymm1, ymm1, [rip + FLIP]
    vextracti128 xmm2, ymm1, 1
    mov rax, [rdx]
    add rax, r9
    mov r10, [rcx]
    vpextrw word ptr [rax], xmm1, 0
    vpextrw word ptr [rax + r10], xmm1, 1
    mov rax, [rdx + 8]
    add rax, r9
    mov r10, [rcx + 8]
    vpextrw word ptr [rax], xmm2, 0
    vpextrw word ptr [rax + r10], xmm2, 1
    NEXT_PAIR
    jnz 1b
2:
    LEAVE_KERNEL

#else
NOT_HERE ti_x86_idct_half
NOT_HERE ti_x86_idct_quarter
#endif
