/* The accurate forward DCT (libjpeg's "islow") and the quantiser, two neighbouring blocks at a time.
 *
 *   uint64_t ti_x86_fdct_row(const uint8_t *src, uint64_t stride, uint64_t pairs, const uint16_t *q,
 *                            int16_t *coefs, uint64_t *masks);
 *
 * Block i is the 8x8 samples at src + 8 * i, rows `stride` apart. Its quantised values go to coefs + 64 * i,
 * row by row, and masks[i] gets a bit for every value that isn't zero, bit k being zigzag position k.
 * `q` has, for each row of the block, 16 rounding terms, 16 reciprocals and 16 scales: the row's eight,
 * twice over. A value becomes ((|v| + round) * reciprocal >> 16) * scale >> 16, signed like v, which is
 * libjpeg-turbo's division.
 *
 * The Blood twin is `fdct_block`.
 */
#include "abi.inc"
#include "words.inc"
#if defined(__x86_64__)

#ifdef _WIN32
    .section .rdata, "dr"
#elif defined(__APPLE__)
    .section __TEXT,__const
#else
    .section .rodata
#endif
    .p2align 5
/* Factors for (t13, t12), (t4, t7) and (t5, t6). */
F2:       PAIR 10703, 4433
F6:       PAIR 4433, -10704
F7_A:     PAIR -11363, 2260
F7_B:     PAIR 9633, -6436
F5_A:     PAIR 9633, 6437
F5_B:     PAIR 2261, -11362
F3_A:     PAIR -6436, 9633
F3_B:     PAIR -11362, -2259
F1_A:     PAIR 2260, 11363
F1_B:     PAIR 6437, 9633
MIDDLE:   .rept 16
          .short 128
          .endr
TWO:      .rept 16
          .short 2
          .endr
HALF1:    .rept 8
          .long 1024
          .endr
HALF2:    .rept 8
          .long 16384
          .endr
/* Zg_p takes group g of 16 zigzag positions from bytes 16p to 16p + 15 of the block. */
Z00:      .rept 2
          .byte 0, 1, 8, 128, 9, 2, 3, 10, 128, 128, 128, 128, 128, 11, 4, 5
          .endr
Z01:      .rept 2
          .byte 128, 128, 128, 0, 128, 128, 128, 128, 1, 8, 128, 9, 2, 128, 128, 128
          .endr
Z02:      .rept 2
          .byte 128, 128, 128, 128, 128, 128, 128, 128, 128, 128, 0, 128, 128, 128, 128, 128
          .endr
Z10:      .rept 2
          .byte 12, 128, 128, 128, 128, 128, 128, 128, 128, 128, 13, 6, 7, 14, 128, 128
          .endr
Z11:      .rept 2
          .byte 128, 3, 10, 128, 128, 128, 128, 128, 11, 4, 128, 128, 128, 128, 5, 12
          .endr
Z12:      .rept 2
          .byte 128, 128, 128, 1, 8, 128, 9, 2, 128, 128, 128, 128, 128, 128, 128, 128
          .endr
Z13:      .rept 2
          .byte 128, 128, 128, 128, 128, 0, 128, 128, 128, 128, 128, 128, 128, 128, 128, 128
          .endr
Z20:      .rept 2
          .byte 128, 128, 128, 128, 128, 128, 128, 128, 128, 128, 15, 128, 128, 128, 128, 128
          .endr
Z21:      .rept 2
          .byte 128, 128, 128, 128, 128, 128, 128, 128, 13, 6, 128, 7, 14, 128, 128, 128
          .endr
Z22:      .rept 2
          .byte 3, 10, 128, 128, 128, 128, 11, 4, 128, 128, 128, 128, 128, 5, 12, 128
          .endr
Z23:      .rept 2
          .byte 128, 128, 1, 8, 9, 2, 128, 128, 128, 128, 128, 128, 128, 128, 128, 3
          .endr
Z31:      .rept 2
          .byte 128, 128, 128, 128, 128, 15, 128, 128, 128, 128, 128, 128, 128, 128, 128, 128
          .endr
Z32:      .rept 2
          .byte 128, 128, 128, 13, 6, 128, 7, 14, 128, 128, 128, 128, 15, 128, 128, 128
          .endr
Z33:      .rept 2
          .byte 10, 11, 4, 128, 128, 128, 128, 128, 5, 12, 13, 6, 128, 7, 14, 15
          .endr

/* One odd output from (t4, t7) in ymm10, ymm11 and (t5, t6) in ymm12, ymm13. */
.macro ODD out, fa, fb, half, shift
    vpmaddwd ymm0, ymm10, [rip + \fa]
    vpmaddwd ymm1, ymm12, [rip + \fb]
    vpaddd ymm0, ymm0, ymm1
    vpmaddwd ymm1, ymm11, [rip + \fa]
    vpmaddwd ymm2, ymm13, [rip + \fb]
    vpaddd ymm1, ymm1, ymm2
    vpaddd ymm0, ymm0, [rip + \half]
    vpaddd ymm1, ymm1, [rip + \half]
    vpsrad ymm0, ymm0, \shift
    vpsrad ymm1, ymm1, \shift
    vpackssdw \out, ymm0, ymm1
.endm

.macro EVEN out, f, half, shift
    vpmaddwd ymm0, ymm2, [rip + \f]
    vpmaddwd ymm1, ymm3, [rip + \f]
    vpaddd ymm0, ymm0, [rip + \half]
    vpaddd ymm1, ymm1, [rip + \half]
    vpsrad ymm0, ymm0, \shift
    vpsrad ymm1, ymm1, \shift
    vpackssdw \out, ymm0, ymm1
.endm

/* One pass over ymm0-ymm7, results in the same registers. */
.macro FPASS half, shift, first
    vpaddw ymm8, ymm0, ymm7
    vpsubw ymm7, ymm0, ymm7
    vpaddw ymm9, ymm1, ymm6
    vpsubw ymm6, ymm1, ymm6
    vpaddw ymm10, ymm2, ymm5
    vpsubw ymm5, ymm2, ymm5
    vpaddw ymm11, ymm3, ymm4
    vpsubw ymm4, ymm3, ymm4
    vpaddw ymm0, ymm8, ymm11
    vpsubw ymm1, ymm8, ymm11
    vpaddw ymm2, ymm9, ymm10
    vpsubw ymm3, ymm9, ymm10
    vpaddw ymm8, ymm0, ymm2
    vpsubw ymm9, ymm0, ymm2
.if \first
    vpsllw ymm8, ymm8, 2
    vpsllw ymm9, ymm9, 2
.else
    vpaddw ymm8, ymm8, [rip + TWO]
    vpaddw ymm9, ymm9, [rip + TWO]
    vpsraw ymm8, ymm8, 2
    vpsraw ymm9, ymm9, 2
.endif
    vpunpcklwd ymm2, ymm1, ymm3
    vpunpckhwd ymm3, ymm1, ymm3
    EVEN ymm14, F2, \half, \shift
    EVEN ymm15, F6, \half, \shift
    vpunpcklwd ymm10, ymm4, ymm7
    vpunpckhwd ymm11, ymm4, ymm7
    vpunpcklwd ymm12, ymm5, ymm6
    vpunpckhwd ymm13, ymm5, ymm6
    ODD ymm7, F7_A, F7_B, \half, \shift
    ODD ymm5, F5_A, F5_B, \half, \shift
    ODD ymm3, F3_A, F3_B, \half, \shift
    ODD ymm1, F1_A, F1_B, \half, \shift
    vmovdqa ymm0, ymm8
    vmovdqa ymm4, ymm9
    vmovdqa ymm2, ymm14
    vmovdqa ymm6, ymm15
.endm

KERNEL ti_x86_fdct_row
    ENTER
    test rdx, rdx
    jz 2f
    lea r10, [rsi + rsi * 2]
    .p2align 5
1:
    lea rax, [rdi + rsi * 4]
    vmovdqa ymm8, [rip + MIDDLE]
    vpmovzxbw ymm0, [rdi]
    vpmovzxbw ymm1, [rdi + rsi]
    vpmovzxbw ymm2, [rdi + rsi * 2]
    vpmovzxbw ymm3, [rdi + r10]
    vpmovzxbw ymm4, [rax]
    vpmovzxbw ymm5, [rax + rsi]
    vpmovzxbw ymm6, [rax + rsi * 2]
    vpmovzxbw ymm7, [rax + r10]
    .irp r, 0, 1, 2, 3, 4, 5, 6, 7
    vpsubw ymm\r, ymm\r, ymm8
    .endr
    TURN
    FPASS HALF1, 11, 1
    TURN
    FPASS HALF2, 15, 0
    .irp r, 0, 1, 2, 3, 4, 5, 6, 7
    vpabsw ymm8, ymm\r
    vpaddw ymm8, ymm8, [rcx + 96 * \r]
    vpmulhuw ymm8, ymm8, [rcx + 96 * \r + 32]
    vpmulhuw ymm8, ymm8, [rcx + 96 * \r + 64]
    vpsignw ymm\r, ymm8, ymm\r
    vmovdqu [r8 + 16 * \r], xmm\r
    vextracti128 [r8 + 16 * \r + 128], ymm\r, 1
    .endr
    vpacksswb ymm0, ymm0, ymm1
    vpacksswb ymm1, ymm2, ymm3
    vpacksswb ymm2, ymm4, ymm5
    vpacksswb ymm3, ymm6, ymm7
    vpshufb ymm4, ymm0, [rip + Z00]
    vpshufb ymm8, ymm1, [rip + Z01]
    vpshufb ymm9, ymm2, [rip + Z02]
    vpor ymm4, ymm4, ymm8
    vpor ymm4, ymm4, ymm9
    vpshufb ymm5, ymm0, [rip + Z10]
    vpshufb ymm8, ymm1, [rip + Z11]
    vpshufb ymm9, ymm2, [rip + Z12]
    vpshufb ymm10, ymm3, [rip + Z13]
    vpor ymm5, ymm5, ymm8
    vpor ymm9, ymm9, ymm10
    vpor ymm5, ymm5, ymm9
    vpshufb ymm6, ymm0, [rip + Z20]
    vpshufb ymm8, ymm1, [rip + Z21]
    vpshufb ymm9, ymm2, [rip + Z22]
    vpshufb ymm10, ymm3, [rip + Z23]
    vpor ymm6, ymm6, ymm8
    vpor ymm9, ymm9, ymm10
    vpor ymm6, ymm6, ymm9
    vpshufb ymm7, ymm1, [rip + Z31]
    vpshufb ymm8, ymm2, [rip + Z32]
    vpshufb ymm9, ymm3, [rip + Z33]
    vpor ymm7, ymm7, ymm8
    vpor ymm7, ymm7, ymm9
    vpxor xmm10, xmm10, xmm10
    vperm2i128 ymm0, ymm4, ymm5, 0x20
    vperm2i128 ymm1, ymm6, ymm7, 0x20
    vperm2i128 ymm2, ymm4, ymm5, 0x31
    vperm2i128 ymm3, ymm6, ymm7, 0x31
    vpcmpeqb ymm0, ymm0, ymm10
    vpcmpeqb ymm1, ymm1, ymm10
    vpcmpeqb ymm2, ymm2, ymm10
    vpcmpeqb ymm3, ymm3, ymm10
    vpmovmskb eax, ymm0
    vpmovmskb r11d, ymm1
    shl r11, 32
    or rax, r11
    not rax
    mov [r9], rax
    vpmovmskb eax, ymm2
    vpmovmskb r11d, ymm3
    shl r11, 32
    or rax, r11
    not rax
    mov [r9 + 8], rax
    add rdi, 16
    add r8, 256
    add r9, 16
    dec rdx
    jnz 1b
2:
    LEAVE_KERNEL

#else
NOT_HERE ti_x86_fdct_row
#endif
