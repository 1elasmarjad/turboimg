/* Rows of JPEG samples to R,G,B,255 pixels, with libjpeg's triangle-filter chroma stretch built in.
 *
 *   uint64_t ti_x86_ycc_h2v2(const uint8_t *planes, const uint64_t *row, uint8_t *dst);      4:2:0
 *   uint64_t ti_x86_ycc_h2v1(the same);                                                      4:2:2
 *       `row` holds offsets into `planes`, then the number of pixels: luma, Cb near, Cb far, Cr near,
 *       Cr far, pixels. Near is the chroma row this line lies in; h2v1 ignores far.
 *   uint64_t ti_x86_ycc_h1v1(const uint8_t *y, const uint8_t *cb, const uint8_t *cr, uint8_t *dst,
 *                            uint64_t pixels);                                               4:4:4
 *   uint64_t ti_x86_zip4(const uint8_t *a, const uint8_t *b, const uint8_t *c, const uint8_t *d,
 *                        uint8_t *dst, uint64_t pixels);
 *       Weaves four rows together, no colour maths. Bit 63 of `pixels` asks for every byte inverted.
 *
 * Reads run up to 48 samples past the end of a row and 16 before its start. The sample either side of a
 * stretched chroma row must repeat the one at its edge, which makes the ends come out as libjpeg's special
 * cases. Writes exactly 4 * pixels bytes.
 *
 * The Blood twins are up_h2, up_h2v2 and write_px. LLVM turns their byte shuffles into insert-one-byte
 * chains; these run about ten times as fast.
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
.macro WORDS name, v
\name: .rept 16
    .short \v
    .endr
.endm
WORDS LOW_BYTE, 255
WORDS W1, 1
WORDS W128, 128
/* 7 and 1 for rounding, less 128 before the shift. */
WORDS BIAS22, -2041
WORDS BIAS21, -511
WORDS K_R, 22971
WORDS K_B, 29033
K_G:      PAIR -22554, 18734
HALF_G:   .rept 8
          .long 32768
          .endr
WEAVE:    .rept 2
          .byte 0, 8, 1, 9, 2, 10, 3, 11, 4, 12, 5, 13, 6, 14, 7, 15
          .endr

/* 16 chroma sums: 3 * near + far, `o` samples along. */
.macro SUMS out, near, far, o, t
    vpmovzxbw \out, [\near + \o]
    vpmovzxbw \t, [\far + \o]
    vpaddw \t, \t, \out
    vpaddw \out, \out, \out
    vpaddw \out, \out, \t
.endm

/* The words before and after each of `cur`; prev moves on to cur and cur to next. */
.macro BESIDE prev, cur, next, left, right
    vperm2i128 \left, \prev, \cur, 0x21
    vpalignr \left, \cur, \left, 14
    vperm2i128 \right, \cur, \next, 0x21
    vpalignr \right, \right, \cur, 2
.endm

/* 32 stretched chroma values less 128, even positions in `e` and odd ones in `o`. */
.macro STRETCH22 near, far, prev, cur, e, o, next, t
    SUMS \next, \near, \far, 16, \t
    BESIDE \prev, \cur, \next, \e, \o
    vpaddw \t, \cur, \cur
    vpaddw \t, \t, \cur
    vpaddw \t, \t, [rip + BIAS22]
    vpaddw \o, \o, \t
    vpaddw \e, \e, \t
    vpaddw \e, \e, [rip + W1]
    vpsraw \o, \o, 4
    vpsraw \e, \e, 4
    vmovdqa \prev, \cur
    vmovdqa \cur, \next
.endm

.macro STRETCH21 near, prev, cur, e, o, next, t
    vpmovzxbw \next, [\near + 16]
    BESIDE \prev, \cur, \next, \e, \o
    vpaddw \t, \cur, \cur
    vpaddw \t, \t, \cur
    vpaddw \t, \t, [rip + BIAS21]
    vpaddw \e, \e, \t
    vpaddw \o, \o, \t
    vpaddw \o, \o, [rip + W1]
    vpsraw \e, \e, 2
    vpsraw \o, \o, 2
    vmovdqa \prev, \cur
    vmovdqa \cur, \next
.endm

/* Sixteen pixels as words. The green sum is rounded once, so it needs 32 bits. */
.macro COLOR y, cb, cr, r, g, b, t
    vpunpcklwd \g, \cb, \cr
    vpunpckhwd \t, \cb, \cr
    vpmaddwd \g, \g, [rip + K_G]
    vpmaddwd \t, \t, [rip + K_G]
    vpaddd \g, \g, [rip + HALF_G]
    vpaddd \t, \t, [rip + HALF_G]
    vpsrad \g, \g, 16
    vpsrad \t, \t, 16
    vpackssdw \g, \g, \t
    vpsubw \g, \g, \cr
    vpaddw \g, \g, \y
    vpaddw \r, \cr, \cr
    vpmulhrsw \r, \r, [rip + K_R]
    vpaddw \r, \r, \y
    vpaddw \b, \cb, \cb
    vpmulhrsw \b, \b, [rip + K_B]
    vpaddw \b, \b, \y
.endm

/* Four byte rows in ymm9-ymm12, in pixel order within each half, to 32 pixels in ymm4-ymm7. */
.macro ZIP
    vpunpcklbw ymm4, ymm9, ymm10
    vpunpckhbw ymm5, ymm9, ymm10
    vpunpcklbw ymm6, ymm11, ymm12
    vpunpckhbw ymm7, ymm11, ymm12
    vpunpcklwd ymm8, ymm4, ymm6
    vpunpckhwd ymm9, ymm4, ymm6
    vpunpcklwd ymm10, ymm5, ymm7
    vpunpckhwd ymm11, ymm5, ymm7
    vperm2i128 ymm4, ymm8, ymm9, 0x20
    vperm2i128 ymm5, ymm10, ymm11, 0x20
    vperm2i128 ymm6, ymm8, ymm9, 0x31
    vperm2i128 ymm7, ymm10, ymm11, 0x31
.endm

/* Chroma words Cb in ymm4 (even), ymm5 (odd), Cr in ymm6, ymm7, luma at r8. */
.macro PIXELS
    vmovdqu ymm8, [r8]
    vpand ymm8, ymm8, [rip + LOW_BYTE]
    COLOR ymm8, ymm4, ymm6, ymm9, ymm10, ymm11, ymm12
    vmovdqu ymm8, [r8]
    vpsrlw ymm8, ymm8, 8
    COLOR ymm8, ymm5, ymm7, ymm4, ymm6, ymm12, ymm13
    vmovdqa ymm13, [rip + WEAVE]
    vpackuswb ymm9, ymm9, ymm4
    vpackuswb ymm10, ymm10, ymm6
    vpackuswb ymm11, ymm11, ymm12
    vpshufb ymm9, ymm9, ymm13
    vpshufb ymm10, ymm10, ymm13
    vpshufb ymm11, ymm11, ymm13
    vmovdqa ymm12, ymm15
    ZIP
.endm

.macro LOAD_ROWS
    mov r8, [rsi]
    mov r9, [rsi + 8]
    mov r10, [rsi + 16]
    mov r11, [rsi + 24]
    mov rax, [rsi + 32]
    mov rcx, [rsi + 40]
    add r8, rdi
    add r9, rdi
    add r10, rdi
    add r11, rdi
    add rax, rdi
.endm

/* Stores 32 pixels, or what is left of them. `step` is how far the chroma pointers move. */
.macro STORE step
    cmp rcx, 32
    jb 3f
    vmovdqu [rdx], ymm4
    vmovdqu [rdx + 32], ymm5
    vmovdqu [rdx + 64], ymm6
    vmovdqu [rdx + 96], ymm7
    add rdx, 128
    add r8, 32
    add r9, \step
    add r10, \step
    add r11, \step
    add rax, \step
    sub rcx, 32
    jnz 1b
    jmp 2f
3:
    vmovdqa [rsp], ymm4
    vmovdqa [rsp + 32], ymm5
    vmovdqa [rsp + 64], ymm6
    vmovdqa [rsp + 96], ymm7
    mov rsi, rsp
    mov rdi, rdx
    shl rcx, 2
    rep movsb
2:
.endm

KERNEL ti_x86_ycc_h2v2
    ENTER
    SLOTS 4
    LOAD_ROWS
    test rcx, rcx
    jz 2f
    vpcmpeqd ymm15, ymm15, ymm15
    SUMS ymm0, r9, r10, -16, ymm4
    SUMS ymm1, r9, r10, 0, ymm4
    SUMS ymm2, r11, rax, -16, ymm4
    SUMS ymm3, r11, rax, 0, ymm4
    .p2align 5
1:
    STRETCH22 r9, r10, ymm0, ymm1, ymm4, ymm5, ymm8, ymm9
    STRETCH22 r11, rax, ymm2, ymm3, ymm6, ymm7, ymm8, ymm9
    PIXELS
    STORE 16
    LEAVE_KERNEL

KERNEL ti_x86_ycc_h2v1
    ENTER
    SLOTS 4
    LOAD_ROWS
    test rcx, rcx
    jz 2f
    vpcmpeqd ymm15, ymm15, ymm15
    vpmovzxbw ymm0, [r9 - 16]
    vpmovzxbw ymm1, [r9]
    vpmovzxbw ymm2, [r11 - 16]
    vpmovzxbw ymm3, [r11]
    .p2align 5
1:
    STRETCH21 r9, ymm0, ymm1, ymm4, ymm5, ymm8, ymm9
    STRETCH21 r11, ymm2, ymm3, ymm6, ymm7, ymm8, ymm9
    PIXELS
    STORE 16
    LEAVE_KERNEL

KERNEL ti_x86_ycc_h1v1
    ENTER
    SLOTS 4
    mov r9, rsi
    mov r11, rdx
    mov rdx, rcx
    mov rcx, r8
    mov r8, rdi
    test rcx, rcx
    jz 2f
    vpcmpeqd ymm15, ymm15, ymm15
    vmovdqa ymm14, [rip + W128]
    .p2align 5
1:
    vmovdqu ymm4, [r9]
    vmovdqu ymm6, [r11]
    vpsrlw ymm5, ymm4, 8
    vpsrlw ymm7, ymm6, 8
    vpand ymm4, ymm4, [rip + LOW_BYTE]
    vpand ymm6, ymm6, [rip + LOW_BYTE]
    vpsubw ymm4, ymm4, ymm14
    vpsubw ymm5, ymm5, ymm14
    vpsubw ymm6, ymm6, ymm14
    vpsubw ymm7, ymm7, ymm14
    PIXELS
    STORE 32
    LEAVE_KERNEL

KERNEL ti_x86_zip4
    ENTER
    SLOTS 4
    mov rax, rcx
    mov r11, rdx
    mov rdx, r8
    mov rcx, r9
    mov r8, rdi
    mov r9, rsi
    mov r10, rcx
    sar r10, 63
    vmovq xmm0, r10
    vpbroadcastq ymm0, xmm0
    btr rcx, 63
    test rcx, rcx
    jz 2f
    .p2align 5
1:
    vpermq ymm9, [r8], 0xd8
    vpermq ymm10, [r9], 0xd8
    vpermq ymm11, [r11], 0xd8
    vpermq ymm12, [rax], 0xd8
    vpunpcklbw ymm4, ymm9, ymm10
    vpunpckhbw ymm5, ymm9, ymm10
    vpunpcklbw ymm6, ymm11, ymm12
    vpunpckhbw ymm7, ymm11, ymm12
    vpunpcklwd ymm8, ymm4, ymm6
    vpunpckhwd ymm9, ymm4, ymm6
    vpunpcklwd ymm10, ymm5, ymm7
    vpunpckhwd ymm11, ymm5, ymm7
    vperm2i128 ymm4, ymm8, ymm9, 0x20
    vperm2i128 ymm5, ymm8, ymm9, 0x31
    vperm2i128 ymm6, ymm10, ymm11, 0x20
    vperm2i128 ymm7, ymm10, ymm11, 0x31
    vpxor ymm4, ymm4, ymm0
    vpxor ymm5, ymm5, ymm0
    vpxor ymm6, ymm6, ymm0
    vpxor ymm7, ymm7, ymm0
    STORE 32
    LEAVE_KERNEL

#else
NOT_HERE ti_x86_ycc_h2v2
NOT_HERE ti_x86_ycc_h2v1
NOT_HERE ti_x86_ycc_h1v1
NOT_HERE ti_x86_zip4
#endif
