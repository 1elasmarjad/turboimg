/* The accurate inverse DCT (libjpeg's "islow"), two blocks at a time: one in each half of every register.
 *
 *   uint64_t ti_x86_idct_full(const int16_t *blks, const uint64_t *from, const uint64_t *at,
 *                             const uint64_t *stride, uint64_t pairs, uint8_t *dst);
 *   uint64_t ti_x86_idct_corner(the same);
 *
 * Block i is 64 dequantised values, row by row, at blks + from[i]. Its 8x8 samples go to dst + at[i], rows
 * stride[i] apart. `corner` is for blocks whose values all lie in the first four
 * rows and columns.
 *
 * The Blood twin is `idct8`. Hand-written because LLVM scatters the word shuffles of the transpose into
 * dozens of single-lane blends; see the parity test in tests/oracle/test_jpeg.py.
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
K_EVEN_A: PAIR 10703, 4433
K_EVEN_B: PAIR 4433, -10704
K_Z3:     PAIR -6436, 9633
K_Z4:     PAIR 9633, 6437
K_71_A:   PAIR -4927, -7373
K_71_B:   PAIR -7373, 4926
K_53_A:   PAIR -4176, -20995
K_53_B:   PAIR -20995, 4177
K_C0:     PAIR 8192, 10703
K_C1:     PAIR 8192, 4433
K_C2:     PAIR 8192, -4433
K_C3:     PAIR 8192, -10703
K_O7:     PAIR 11363, 9633
K_O5:     PAIR 9633, -2259
K_O3:     PAIR 6437, -11362
K_O1:     PAIR 2260, -6436
ROUND1:   .rept 8
          .long 1024
          .endr
ROUND2:   .rept 8
          .long 131072
          .endr
MID:      .rept 32
          .byte 128
          .endr
/* A row's words 0-3 and the next row's 0-3, as (0,2) (0,2) (1,3) (1,3). */
SPLIT:    .rept 2
          .byte 0, 1, 4, 5, 8, 9, 12, 13, 2, 3, 6, 7, 10, 11, 14, 15
          .endr

/* out_k = even + odd, out_(7-k) = even - odd, shifted and packed to words. */
.macro COMBINE even, lo, hi, up, down, t0, t1, shift
    vmovdqa \t0, [rsp + 64 * \even]
    vmovdqa \t1, [rsp + 64 * \even + 32]
    vpaddd \up, \t0, \lo
    vpsubd \down, \t0, \lo
    vpaddd \lo, \t1, \hi
    vpsubd \hi, \t1, \hi
    vpsrad \up, \up, \shift
    vpsrad \down, \down, \shift
    vpsrad \lo, \lo, \shift
    vpsrad \hi, \hi, \shift
    vpackssdw \up, \up, \lo
    vpackssdw \down, \down, \hi
.endm

/* One pass over ymm0-ymm7 (rows 0-7), results in ymm0-ymm7. ymm15 is zero. */
.macro PASS round, shift
    vpunpcklwd ymm8, ymm2, ymm6
    vpunpckhwd ymm9, ymm2, ymm6
    vpmaddwd ymm10, ymm8, [rip + K_EVEN_A]
    vpmaddwd ymm11, ymm9, [rip + K_EVEN_A]
    vpmaddwd ymm8, ymm8, [rip + K_EVEN_B]
    vpmaddwd ymm9, ymm9, [rip + K_EVEN_B]
    vpaddw ymm2, ymm0, ymm4
    vpsubw ymm6, ymm0, ymm4
    vpunpcklwd ymm0, ymm15, ymm2
    vpunpckhwd ymm2, ymm15, ymm2
    vpunpcklwd ymm4, ymm15, ymm6
    vpunpckhwd ymm6, ymm15, ymm6
    vpsrad ymm0, ymm0, 3
    vpsrad ymm2, ymm2, 3
    vpsrad ymm4, ymm4, 3
    vpsrad ymm6, ymm6, 3
    vmovdqa ymm12, [rip + \round]
    vpaddd ymm0, ymm0, ymm12
    vpaddd ymm2, ymm2, ymm12
    vpaddd ymm4, ymm4, ymm12
    vpaddd ymm6, ymm6, ymm12
    vpaddd ymm12, ymm0, ymm10
    vpaddd ymm13, ymm2, ymm11
    vpsubd ymm0, ymm0, ymm10
    vpsubd ymm2, ymm2, ymm11
    vmovdqa [rsp], ymm12
    vmovdqa [rsp + 32], ymm13
    vmovdqa [rsp + 192], ymm0
    vmovdqa [rsp + 224], ymm2
    vpaddd ymm12, ymm4, ymm8
    vpaddd ymm13, ymm6, ymm9
    vpsubd ymm4, ymm4, ymm8
    vpsubd ymm6, ymm6, ymm9
    vmovdqa [rsp + 64], ymm12
    vmovdqa [rsp + 96], ymm13
    vmovdqa [rsp + 128], ymm4
    vmovdqa [rsp + 160], ymm6
    /* Odd rows. z3 = r7 + r3, z4 = r5 + r1. */
    vpaddw ymm8, ymm7, ymm3
    vpaddw ymm9, ymm5, ymm1
    vpunpcklwd ymm10, ymm8, ymm9
    vpunpckhwd ymm11, ymm8, ymm9
    vpmaddwd ymm8, ymm10, [rip + K_Z3]
    vpmaddwd ymm9, ymm11, [rip + K_Z3]
    vpmaddwd ymm10, ymm10, [rip + K_Z4]
    vpmaddwd ymm11, ymm11, [rip + K_Z4]
    vpunpcklwd ymm12, ymm7, ymm1
    vpunpckhwd ymm13, ymm7, ymm1
    vpunpcklwd ymm14, ymm5, ymm3
    vpunpckhwd ymm3, ymm5, ymm3
    vpmaddwd ymm0, ymm12, [rip + K_71_B]
    vpmaddwd ymm1, ymm13, [rip + K_71_B]
    vpaddd ymm0, ymm0, ymm10
    vpaddd ymm1, ymm1, ymm11
    vpmaddwd ymm2, ymm14, [rip + K_53_B]
    vpmaddwd ymm4, ymm3, [rip + K_53_B]
    vpaddd ymm2, ymm2, ymm8
    vpaddd ymm4, ymm4, ymm9
    vpmaddwd ymm14, ymm14, [rip + K_53_A]
    vpmaddwd ymm3, ymm3, [rip + K_53_A]
    vpaddd ymm10, ymm14, ymm10
    vpaddd ymm11, ymm3, ymm11
    vpmaddwd ymm12, ymm12, [rip + K_71_A]
    vpmaddwd ymm13, ymm13, [rip + K_71_A]
    vpaddd ymm8, ymm12, ymm8
    vpaddd ymm9, ymm13, ymm9
    /* tmp3 is in 0,1; tmp2 in 2,4; tmp1 in 10,11; tmp0 in 8,9. */
    COMBINE 0, ymm0, ymm1, ymm12, ymm7, ymm5, ymm6, \shift
    COMBINE 1, ymm2, ymm4, ymm13, ymm6, ymm5, ymm14, \shift
    COMBINE 2, ymm10, ymm11, ymm2, ymm5, ymm3, ymm14, \shift
    COMBINE 3, ymm8, ymm9, ymm3, ymm4, ymm10, ymm14, \shift
    vmovdqa ymm0, ymm12
    vmovdqa ymm1, ymm13
.endm

/* Transposes 8x8 words in each half of ymm0-ymm7. */
.macro TURN
    vpunpcklwd ymm8, ymm0, ymm1
    vpunpckhwd ymm9, ymm0, ymm1
    vpunpcklwd ymm10, ymm2, ymm3
    vpunpckhwd ymm11, ymm2, ymm3
    vpunpcklwd ymm12, ymm4, ymm5
    vpunpckhwd ymm13, ymm4, ymm5
    vpunpcklwd ymm14, ymm6, ymm7
    vpunpckhwd ymm7, ymm6, ymm7
    vpunpckldq ymm0, ymm8, ymm10
    vpunpckhdq ymm1, ymm8, ymm10
    vpunpckldq ymm2, ymm9, ymm11
    vpunpckhdq ymm3, ymm9, ymm11
    vpunpckldq ymm4, ymm12, ymm14
    vpunpckhdq ymm5, ymm12, ymm14
    vpunpckldq ymm6, ymm13, ymm7
    vpunpckhdq ymm7, ymm13, ymm7
    vpunpcklqdq ymm8, ymm0, ymm4
    vpunpckhqdq ymm9, ymm0, ymm4
    vpunpcklqdq ymm10, ymm1, ymm5
    vpunpckhqdq ymm11, ymm1, ymm5
    vpunpcklqdq ymm12, ymm2, ymm6
    vpunpckhqdq ymm13, ymm2, ymm6
    vpunpcklqdq ymm14, ymm3, ymm7
    vpunpckhqdq ymm7, ymm3, ymm7
    vmovdqa ymm0, ymm8
    vmovdqa ymm1, ymm9
    vmovdqa ymm2, ymm10
    vmovdqa ymm3, ymm11
    vmovdqa ymm4, ymm12
    vmovdqa ymm5, ymm13
    vmovdqa ymm6, ymm14
.endm

/* Writes columns ymm0-ymm7 as rows of bytes, then moves on to the next pair of blocks. */
.macro PUT
    vpacksswb ymm0, ymm0, ymm4
    vpacksswb ymm1, ymm1, ymm5
    vpacksswb ymm2, ymm2, ymm6
    vpacksswb ymm3, ymm3, ymm7
    vpunpcklbw ymm4, ymm0, ymm2
    vpunpckhbw ymm5, ymm0, ymm2
    vpunpcklbw ymm6, ymm1, ymm3
    vpunpckhbw ymm7, ymm1, ymm3
    vpunpcklbw ymm0, ymm4, ymm6
    vpunpckhbw ymm1, ymm4, ymm6
    vpunpcklbw ymm2, ymm5, ymm7
    vpunpckhbw ymm3, ymm5, ymm7
    vmovdqa ymm8, [rip + MID]
    vpunpckldq ymm4, ymm0, ymm2
    vpunpckhdq ymm5, ymm0, ymm2
    vpunpckldq ymm6, ymm1, ymm3
    vpunpckhdq ymm7, ymm1, ymm3
    vpaddb ymm4, ymm4, ymm8
    vpaddb ymm5, ymm5, ymm8
    vpaddb ymm6, ymm6, ymm8
    vpaddb ymm7, ymm7, ymm8
    mov rax, [rdx]
    mov r10, [rcx]
    add rax, r9
    lea r11, [r10 + r10 * 2]
    vmovq [rax], xmm4
    vmovhps [rax + r10], xmm4
    vmovq [rax + r10 * 2], xmm5
    vmovhps [rax + r11], xmm5
    lea rax, [rax + r10 * 4]
    vmovq [rax], xmm6
    vmovhps [rax + r10], xmm6
    vmovq [rax + r10 * 2], xmm7
    vmovhps [rax + r11], xmm7
    vextracti128 xmm4, ymm4, 1
    vextracti128 xmm5, ymm5, 1
    vextracti128 xmm6, ymm6, 1
    vextracti128 xmm7, ymm7, 1
    mov rax, [rdx + 8]
    mov r10, [rcx + 8]
    add rax, r9
    lea r11, [r10 + r10 * 2]
    vmovq [rax], xmm4
    vmovhps [rax + r10], xmm4
    vmovq [rax + r10 * 2], xmm5
    vmovhps [rax + r11], xmm5
    lea rax, [rax + r10 * 4]
    vmovq [rax], xmm6
    vmovhps [rax + r10], xmm6
    vmovq [rax + r10 * 2], xmm7
    vmovhps [rax + r11], xmm7
    add rsi, 16
    add rdx, 16
    add rcx, 16
    dec r8
.endm

KERNEL ti_x86_idct_full
    ENTER
    SLOTS 8
    test r8, r8
    jz 2f
    vpxor xmm15, xmm15, xmm15
    .p2align 5
1:
    mov rax, [rsi]
    mov r10, [rsi + 8]
    lea rax, [rdi + rax * 2]
    lea r10, [rdi + r10 * 2]
    .irp r, 0, 1, 2, 3, 4, 5, 6, 7
    vmovdqu xmm\r, [rax + 16 * \r]
    vinserti128 ymm\r, ymm\r, [r10 + 16 * \r], 1
    .endr
    PASS ROUND1, 11
    TURN
    PASS ROUND2, 18
    PUT
    jnz 1b
2:
    LEAVE_KERNEL

/* Eight outputs from `e` = (v0, v2) pairs and `o` = (v1, v3) pairs, before shifting; e and o are lost.
 * r0..r3 get the sums (outputs 0-3), d0..d3 the differences (7-4). */
.macro HALF e, o, r0, r1, r2, r3, d0, d1, d2, d3, t, round
    vpmaddwd \r0, \e, [rip + K_C0]
    vpmaddwd \r1, \e, [rip + K_C1]
    vpmaddwd \r2, \e, [rip + K_C2]
    vpmaddwd \r3, \e, [rip + K_C3]
    vmovdqa \t, [rip + \round]
    vpaddd \r0, \r0, \t
    vpaddd \r1, \r1, \t
    vpaddd \r2, \r2, \t
    vpaddd \r3, \r3, \t
    vpmaddwd \t, \o, [rip + K_O7]
    vpsubd \d0, \r0, \t
    vpaddd \r0, \r0, \t
    vpmaddwd \t, \o, [rip + K_O5]
    vpsubd \d1, \r1, \t
    vpaddd \r1, \r1, \t
    vpmaddwd \t, \o, [rip + K_O3]
    vpsubd \d2, \r2, \t
    vpaddd \r2, \r2, \t
    vpmaddwd \t, \o, [rip + K_O1]
    vpsubd \d3, \r3, \t
    vpaddd \r3, \r3, \t
.endm

KERNEL ti_x86_idct_corner
    ENTER
    SLOTS 8
    test r8, r8
    jz 2f
    .p2align 5
1:
    mov rax, [rsi]
    mov r10, [rsi + 8]
    lea rax, [rdi + rax * 2]
    lea r10, [rdi + r10 * 2]
    .irp r, 0, 1, 2, 3
    vmovq xmm\r, qword ptr [rax + 16 * \r]
    vinserti128 ymm\r, ymm\r, [r10 + 16 * \r], 1
    .endr
    vpunpcklwd ymm8, ymm0, ymm2
    vpunpcklwd ymm9, ymm1, ymm3
    HALF ymm8, ymm9, ymm0, ymm1, ymm2, ymm3, ymm7, ymm6, ymm5, ymm4, ymm10, ROUND1
    .irp r, 0, 1, 2, 3, 4, 5, 6, 7
    vpsrad ymm\r, ymm\r, 11
    .endr
    vpackssdw ymm0, ymm0, ymm1
    vpackssdw ymm1, ymm2, ymm3
    vpackssdw ymm2, ymm4, ymm5
    vpackssdw ymm3, ymm6, ymm7
    vmovdqa ymm8, [rip + SPLIT]
    vpshufb ymm0, ymm0, ymm8
    vpshufb ymm1, ymm1, ymm8
    vpshufb ymm2, ymm2, ymm8
    vpshufb ymm3, ymm3, ymm8
    vpunpcklqdq ymm8, ymm0, ymm1
    vpunpckhqdq ymm9, ymm0, ymm1
    vpunpcklqdq ymm14, ymm2, ymm3
    vpunpckhqdq ymm15, ymm2, ymm3
    HALF ymm8, ymm9, ymm0, ymm1, ymm2, ymm3, ymm7, ymm6, ymm5, ymm4, ymm10, ROUND2
    .irp r, 0, 1, 2, 3, 4, 5, 6, 7
    vpsrad ymm\r, ymm\r, 18
    .endr
    .irp r, 4, 5, 6, 7
    vmovdqa [rsp + 32 * \r - 128], ymm\r
    .endr
    HALF ymm14, ymm15, ymm8, ymm9, ymm10, ymm11, ymm7, ymm6, ymm5, ymm4, ymm12, ROUND2
    .irp r, 4, 5, 6, 7, 8, 9, 10, 11
    vpsrad ymm\r, ymm\r, 18
    .endr
    vpackssdw ymm0, ymm0, ymm8
    vpackssdw ymm1, ymm1, ymm9
    vpackssdw ymm2, ymm2, ymm10
    vpackssdw ymm3, ymm3, ymm11
    .irp r, 4, 5, 6, 7
    vmovdqa ymm8, [rsp + 32 * \r - 128]
    vpackssdw ymm\r, ymm8, ymm\r
    .endr
    PUT
    jnz 1b
2:
    LEAVE_KERNEL

#else
NOT_HERE ti_x86_idct_full
NOT_HERE ti_x86_idct_corner
#endif
