/* R,G,B,x pixels to JPEG component rows, chroma averaged on the way.
 *
 *   uint64_t ti_x86_split_420(const uint8_t *row0, const uint8_t *row1, uint8_t *planes,
 *                             const uint64_t *at, uint64_t pixels);
 *       Two rows. `at` holds offsets into `planes`: luma of row 0, of row 1, Cb, Cr.
 *   uint64_t ti_x86_split_422(const uint8_t *row, uint8_t *planes, const uint64_t *at, uint64_t pixels);
 *   uint64_t ti_x86_split_444(the same);        `at`: luma, Cb, Cr
 *   uint64_t ti_x86_unzip4(the same, uint64_t flip);
 *       The four bytes of every pixel to four rows, xor-ed with `flip`, a byte repeated eight times.
 *
 * `pixels` is a multiple of 32. Sums are libjpeg's: 16-bit fixed point, chroma rounded per pixel, then
 * averaged with a bias of 0,1 (two values) or 1,2 (four) on alternate samples.
 *
 * The Blood twins are in split.blood.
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
/* The pairs are (R, B) and (G, G). Chroma is subtracted from its offset, as 32768 only fits negated. */
Y_RB:     PAIR 19595, 7471
Y_GG:     PAIR 19235, 19235
CB_RB:    PAIR 11059, -32768
CB_GG:    PAIR 21709, 0
CR_RB:    PAIR -32768, 5329
CR_GG:    PAIR 27439, 0
ONES:     PAIR 1, 1
LOW:      .rept 8
          .long 0x00ff00ff
          .endr
HALF:     .rept 8
          .long 32768
          .endr
MIDPOINT:   .rept 8
          .long 8421375
          .endr
BIAS4:    .rept 4
          .long 1, 2
          .endr
BIAS2:    .rept 4
          .long 0, 1
          .endr
GG:       .rept 2
          .byte 1, 128, 1, 128, 5, 128, 5, 128, 9, 128, 9, 128, 13, 128, 13, 128
          .endr
GROUP:    .rept 2
          .byte 0, 4, 8, 12, 1, 5, 9, 13, 2, 6, 10, 14, 3, 7, 11, 15
          .endr
ORDER:    .long 0, 4, 1, 5, 2, 6, 3, 7

/* Eight pixels at [src] to 32-bit y, cb and cr. */
.macro CONVERT src, y, cb, cr
    vmovdqu ymm12, [\src]
    vpshufb ymm13, ymm12, [rip + GG]
    vpand ymm12, ymm12, [rip + LOW]
    vpmaddwd \y, ymm12, [rip + Y_RB]
    vpmaddwd ymm14, ymm13, [rip + Y_GG]
    vpaddd \y, \y, [rip + HALF]
    vpaddd \y, \y, ymm14
    vpsrld \y, \y, 16
    vpmaddwd \cb, ymm12, [rip + CB_RB]
    vpmaddwd ymm14, ymm13, [rip + CB_GG]
    vpaddd ymm14, ymm14, \cb
    vpsubd \cb, ymm15, ymm14
    vpsrld \cb, \cb, 16
    vpmaddwd \cr, ymm12, [rip + CR_RB]
    vpmaddwd ymm14, ymm13, [rip + CR_GG]
    vpaddd ymm14, ymm14, \cr
    vpsubd \cr, ymm15, ymm14
    vpsrld \cr, \cr, 16
.endm

.macro CONVERT32 src
    CONVERT \src, ymm0, ymm4, ymm8
    CONVERT \src + 32, ymm1, ymm5, ymm9
    CONVERT \src + 64, ymm2, ymm6, ymm10
    CONVERT \src + 96, ymm3, ymm7, ymm11
.endm

/* Four registers of 32-bit values below 256 to 32 bytes in order. */
.macro BYTES a, b, c, d
    vpackssdw \a, \a, \b
    vpackssdw \c, \c, \d
    vpackuswb \a, \a, \c
    vmovdqa ymm14, [rip + ORDER]
    vpermd \a, ymm14, \a
.endm

/* Neighbouring sums of a-d to 16 words, in the order AVERAGE wants. */
.macro NEIGHBOURS a, b, c, d, bias, shift
    vpackssdw \a, \a, \b
    vpackssdw \c, \c, \d
    vpmaddwd \a, \a, [rip + ONES]
    vpmaddwd \c, \c, [rip + ONES]
    vpaddd \a, \a, [rip + \bias]
    vpaddd \c, \c, [rip + \bias]
    vpsrld \a, \a, \shift
    vpsrld \c, \c, \shift
    vpackssdw \a, \a, \c
.endm

/* Cb sums in ymm4-ymm7 and Cr in ymm8-ymm11 to 16 bytes each, at [cb] and [cr]. */
.macro AVERAGE bias, shift, cb, cr
    NEIGHBOURS ymm4, ymm5, ymm6, ymm7, \bias, \shift
    NEIGHBOURS ymm8, ymm9, ymm10, ymm11, \bias, \shift
    vpackuswb ymm4, ymm4, ymm8
    vextracti128 xmm5, ymm4, 1
    vpunpcklwd xmm6, xmm4, xmm5
    vpunpckhwd xmm7, xmm4, xmm5
    vmovdqu [\cb], xmm6
    vmovdqu [\cr], xmm7
.endm

KERNEL ti_x86_split_420
    ENTER
    SLOTS 8
    mov r9, [rcx]
    mov r10, [rcx + 8]
    mov r11, [rcx + 16]
    mov rcx, [rcx + 24]
    add r9, rdx
    add r10, rdx
    add r11, rdx
    add rcx, rdx
    shr r8, 5
    jz 2f
    vmovdqa ymm15, [rip + MIDPOINT]
    .p2align 5
1:
    CONVERT32 rdi
    BYTES ymm0, ymm1, ymm2, ymm3
    vmovdqu [r9], ymm0
    .irp r, 4, 5, 6, 7, 8, 9, 10, 11
    vmovdqa [rsp + 32 * \r - 128], ymm\r
    .endr
    CONVERT32 rsi
    BYTES ymm0, ymm1, ymm2, ymm3
    vmovdqu [r10], ymm0
    .irp r, 4, 5, 6, 7, 8, 9, 10, 11
    vpaddd ymm\r, ymm\r, [rsp + 32 * \r - 128]
    .endr
    AVERAGE BIAS4, 2, r11, rcx
    add rdi, 128
    add rsi, 128
    add r9, 32
    add r10, 32
    add r11, 16
    add rcx, 16
    dec r8
    jnz 1b
2:
    LEAVE_KERNEL

.macro THREE_ROWS
    mov r9, [rdx]
    mov r10, [rdx + 8]
    mov r11, [rdx + 16]
    add r9, rsi
    add r10, rsi
    add r11, rsi
    shr rcx, 5
.endm

KERNEL ti_x86_split_422
    ENTER
    THREE_ROWS
    jz 2f
    vmovdqa ymm15, [rip + MIDPOINT]
    .p2align 5
1:
    CONVERT32 rdi
    BYTES ymm0, ymm1, ymm2, ymm3
    vmovdqu [r9], ymm0
    AVERAGE BIAS2, 1, r10, r11
    add rdi, 128
    add r9, 32
    add r10, 16
    add r11, 16
    dec rcx
    jnz 1b
2:
    LEAVE_KERNEL

KERNEL ti_x86_split_444
    ENTER
    THREE_ROWS
    jz 2f
    vmovdqa ymm15, [rip + MIDPOINT]
    .p2align 5
1:
    CONVERT32 rdi
    BYTES ymm0, ymm1, ymm2, ymm3
    BYTES ymm4, ymm5, ymm6, ymm7
    BYTES ymm8, ymm9, ymm10, ymm11
    vmovdqu [r9], ymm0
    vmovdqu [r10], ymm4
    vmovdqu [r11], ymm8
    add rdi, 128
    add r9, 32
    add r10, 32
    add r11, 32
    dec rcx
    jnz 1b
2:
    LEAVE_KERNEL

KERNEL ti_x86_unzip4
    ENTER
    vmovq xmm15, r8
    vpbroadcastq ymm15, xmm15
    mov rax, [rdx + 24]
    THREE_ROWS
    jz 2f
    add rax, rsi
    vmovdqa ymm12, [rip + GROUP]
    vmovdqa ymm13, [rip + ORDER]
    .p2align 5
1:
    .irp r, 0, 1, 2, 3
    vmovdqu ymm\r, [rdi + 32 * \r]
    vpshufb ymm\r, ymm\r, ymm12
    vpxor ymm\r, ymm\r, ymm15
    .endr
    vpunpckldq ymm4, ymm0, ymm1
    vpunpckhdq ymm5, ymm0, ymm1
    vpunpckldq ymm6, ymm2, ymm3
    vpunpckhdq ymm7, ymm2, ymm3
    vpunpcklqdq ymm0, ymm4, ymm6
    vpunpckhqdq ymm1, ymm4, ymm6
    vpunpcklqdq ymm2, ymm5, ymm7
    vpunpckhqdq ymm3, ymm5, ymm7
    .irp r, 0, 1, 2, 3
    vpermd ymm\r, ymm13, ymm\r
    .endr
    vmovdqu [r9], ymm0
    vmovdqu [r10], ymm1
    vmovdqu [r11], ymm2
    vmovdqu [rax], ymm3
    add rdi, 128
    add r9, 32
    add r10, 32
    add r11, 32
    add rax, 32
    dec rcx
    jnz 1b
2:
    LEAVE_KERNEL

#else
NOT_HERE ti_x86_split_420
NOT_HERE ti_x86_split_422
NOT_HERE ti_x86_split_444
NOT_HERE ti_x86_unzip4
#endif
