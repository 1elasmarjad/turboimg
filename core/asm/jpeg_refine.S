/* A progressive JPEG scan that adds one bit to coefficients already known and announces new ones.
 *
 *   uint64_t ti_x86_refine(const uint8_t *bytes, const uint32_t *codes, const uint64_t *in, uint64_t *sets,
 *                          uint64_t blocks, uint64_t *status);
 *
 * Every step here waits for the one before it, so the point is a short chain: positions are sets with bit k
 * for zigzag position k, "the r-th zero" is one pdep, and all correction bits of a stretch are dealt out by
 * another. For that the bits of every input byte are reversed, first bit lowest.
 *
 * bytes   the scan's data, with 256 readable bytes past the end
 * codes   1024 entries by the next ten bits, then 18 largest codes, 18 offsets, 256 entries by code rank.
 *         An entry is `length | (length + 1) << 8 | (1 << zeros) << 16` for a new value. Others have bit 15 set
 *         and bits 8-9 for the kind: 0 end of blocks (zeros in 16-19), 1 sixteen zeros, 2 nothing, 3 longer code.
 * in      how many bytes the data has, the scan's positions, bytes from a block's set to its set of negative
 *         values, and to its set of added bits
 * sets    the first block's set
 * status  1 if all went well, and where reading ended, in bits
 *
 * The Blood twin is in core/codecs/jpeg/refine.blood.
 */
#include "abi.inc"
#if defined(__x86_64__)

/* At least 56 bits into rax. */
.macro REFILL t
    mov \t, [rdi]
    shlx \t, \t, rbx
    or rax, \t
    mov \t, 63
    sub \t, rbx
    shr \t, 3
    add rdi, \t
    or ebx, 56
.endm

/* The next bits of the file, one for each position in rcx. */
.macro DEAL
    pdep rcx, rax, rcx
    shrx rax, rax, r9
    sub ebx, r9d
    or [r8 + r13], rcx
.endm

/* The same for more positions than rax may have bits for. */
.macro DEAL_BY_HALVES
    mov [rsp + 56], rcx
    mov ecx, ecx
    popcnt r9, rcx
    REFILL rdx
    DEAL
    mov ecx, [rsp + 60]
    shl rcx, 32
    popcnt r9, rcx
    REFILL rdx
    DEAL
.endm

KERNEL ti_x86_refine
    ENTER
    sub rsp, 96
    mov [rsp], rbx
    mov [rsp + 8], r12
    mov [rsp + 16], r13
    mov [rsp + 24], r14
    mov [rsp + 32], r15
    mov [rsp + 64], r9
    mov [rsp + 72], rdi
    /* rdi is up to 8 bytes ahead of the bits in use. */
    mov r9, [rdx]
    lea r9, [r9 + rdi + 8]
    mov [rsp + 40], r9
    mov r11, [rdx + 8]
    mov r12, [rdx + 16]
    mov r13, [rdx + 24]
    lea r9, [rcx + r8 * 8]
    mov [rsp + 48], r9
    mov r8, rcx
    xor eax, eax
    xor ebx, ebx
    xor r10d, r10d
    cmp r8, r9
    jae 90f

    .p2align 5
10: /* a block */
    cmp rdi, [rsp + 40]
    ja 80f
    mov r15, [r8]
    mov r14, r11
    and r15, r11
    test r10, r10
    jnz 40f

    .p2align 4
20: /* a symbol */
    REFILL rcx
    mov edx, eax
    and edx, 1023
    mov edx, [rsi + rdx * 4]
    test edx, 0x8000
    jnz 50f
21:
    movzx ecx, dh
    shrx rax, rax, rdx
    sub ebx, ecx
    mov ecx, eax
    shr rax, 1
    shr edx, 16
    andn r9, r15, r14
    pdep rdx, rdx, r9
    and ecx, 1
    test rdx, rdx
    jz 80f
    dec rcx
    and rcx, rdx
    or [r8 + r12], rcx
    or [r8], rdx
    or [r8 + r13], rdx
22:
    lea rcx, [rdx - 1]
    and rcx, r14
    and rcx, r15
    blsmsk rdx, rdx
    andn r14, rdx, r14
    popcnt r9, rcx
    cmp r9d, 32
    ja 30f
    DEAL
23:
    test r14, r14
    jnz 20b
    add r8, 8
    cmp r8, [rsp + 48]
    jb 10b
    jmp 90f

30:
    DEAL_BY_HALVES
    jmp 23b

40: /* nothing new in what is left of the block */
    and r14, r15
    jz 42f
    mov rcx, r14
    REFILL rdx
    popcnt r9, rcx
    cmp r9d, 56
    ja 45f
    DEAL
42:
    dec r10
    add r8, 8
    cmp r8, [rsp + 48]
    jb 10b
    jmp 90f
45:
    DEAL_BY_HALVES
    jmp 42b

50: /* anything but a new value */
    mov ecx, edx
    shr ecx, 8
    and ecx, 3
    cmp ecx, 1
    je 60f
    ja 70f
    /* The end of this block and maybe of many more: a one, then the count's lower bits, highest first. */
    movzx ecx, dl
    shrx rax, rax, rcx
    sub ebx, ecx
    shr edx, 16
    sub ebx, edx
    mov r10d, 1
51:
    sub edx, 1
    jc 40b
    shr rax, 1
    adc r10, r10
    jmp 51b

60: /* sixteen zeros */
    movzx ecx, dl
    shrx rax, rax, rcx
    sub ebx, ecx
    mov edx, 0x8000
    andn r9, r15, r14
    pdep rdx, rdx, r9
    test rdx, rdx
    jz 80f
    jmp 22b

70: /* a code of 11 to 16 bits, or none */
    cmp ecx, 3
    jne 80f
    mov ecx, eax
    mov r9d, 16
71:
    shr ecx, 1
    adc edx, edx
    dec r9d
    jnz 71b
    movzx edx, dx
    mov ecx, 11
72:
    mov r9d, 16
    sub r9d, ecx
    shrx r9d, edx, r9d
    cmp r9d, [rsi + rcx * 4 + 4096]
    jle 73f
    inc ecx
    cmp ecx, 17
    jb 72b
    jmp 80f
73:
    add r9d, [rsi + rcx * 4 + 4168]
    movzx r9d, r9b
    mov edx, [rsi + r9 * 4 + 4240]
    /* The entry has no length yet. */
    or edx, ecx
    test edx, 0x8000
    jnz 74f
    inc ecx
    shl ecx, 8
    or edx, ecx
    jmp 21b
74:
    mov ecx, edx
    shr ecx, 8
    and ecx, 3
    cmp ecx, 2
    jae 80f
    jmp 50b

80:
    xor edx, edx
    jmp 91f
90:
    mov edx, 1
91:
    mov r9, [rsp + 64]
    mov [r9], rdx
    sub rdi, [rsp + 72]
    shl rdi, 3
    sub rdi, rbx
    mov [r9 + 8], rdi
    mov rbx, [rsp]
    mov r12, [rsp + 8]
    mov r13, [rsp + 16]
    mov r14, [rsp + 24]
    mov r15, [rsp + 32]
    LEAVE_KERNEL

#else
NOT_HERE ti_x86_refine
#endif
