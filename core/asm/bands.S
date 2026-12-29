/* Splits four-byte pixels into planes in one pass over the pixels.
 *
 *   uint64_t ti_x86_split_bands(const uint8_t *src, uint64_t base, const uint64_t *at, uint64_t blocks,
 *                               uint64_t which);
 *       `blocks` groups of 32 pixels. Source byte k goes to `base + at[k]`. `which` says how many planes:
 *       2 takes bytes 0 and 3, 3 takes 0 to 2, 4 takes all.
 *   uint64_t ti_x86_address(uint8_t *p);
 *       `p` as a number, so several threads can write parts of one buffer that aren't in one piece.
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
BYTES:  .rept 2
        .byte 0, 4, 8, 12, 1, 5, 9, 13, 2, 6, 10, 14, 3, 7, 11, 15
        .endr
ORDER:  .long 0, 4, 1, 5, 2, 6, 3, 7

/* ymm0-3 get bytes 0-3 of 32 pixels. */
.macro GATHER
    .irp r, 0, 1, 2, 3
    vmovdqu ymm\r, [rdi + 32 * \r]
    vpshufb ymm\r, ymm\r, ymm12
    .endr
    vpunpckldq ymm4, ymm0, ymm1
    vpunpckhdq ymm5, ymm0, ymm1
    vpunpckldq ymm6, ymm2, ymm3
    vpunpckhdq ymm7, ymm2, ymm3
    vpunpcklqdq ymm0, ymm4, ymm6
    vpunpckhqdq ymm1, ymm4, ymm6
    vpunpcklqdq ymm2, ymm5, ymm7
    vpunpckhqdq ymm3, ymm5, ymm7
    add rdi, 128
.endm
.macro PUT r, to
    vpermd ymm\r, ymm13, ymm\r
    vmovdqu [\to], ymm\r
    add \to, 32
.endm

KERNEL ti_x86_split_bands
    ENTER
    mov r9, [rdx]
    mov r10, [rdx + 8]
    mov r11, [rdx + 16]
    mov rax, [rdx + 24]
    add r9, rsi
    add r10, rsi
    add r11, rsi
    add rax, rsi
    vmovdqa ymm12, [rip + BYTES]
    vmovdqa ymm13, [rip + ORDER]
    test rcx, rcx
    jz 9f
    cmp r8, 3
    je 3f
    ja 4f
    .p2align 5
2:
    GATHER
    PUT 0, r9
    PUT 3, rax
    dec rcx
    jnz 2b
    jmp 9f
    .p2align 5
3:
    GATHER
    PUT 0, r9
    PUT 1, r10
    PUT 2, r11
    dec rcx
    jnz 3b
    jmp 9f
    .p2align 5
4:
    GATHER
    PUT 0, r9
    PUT 1, r10
    PUT 2, r11
    PUT 3, rax
    dec rcx
    jnz 4b
9:
    LEAVE_KERNEL

KERNEL ti_x86_address
#ifdef _WIN32
    mov rax, rcx
#else
    mov rax, rdi
#endif
    ret

#else
NOT_HERE ti_x86_split_bands
NOT_HERE ti_x86_address
#endif
