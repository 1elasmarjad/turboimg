/* Quantised blocks to Huffman codes.
 *
 *   uint64_t ti_x86_pack(const int16_t *coefs, const uint64_t *masks, uint64_t *run, const uint32_t *joined,
 *                        uint64_t *out);
 *
 * Codes run[3] MCUs. The Blood twin is `pack_twin` in core/codecs/jpeg_encode/bits.blood, which describes the
 * arguments. Hand-written because the loop runs once per coefficient and LLVM keeps the writer's place in
 * memory: the bits wait at the bottom of rbx here, r12 says how many more fit.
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
    .p2align 6
NATURAL:
    .byte 0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5
    .byte 12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21, 28
    .byte 35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51
    .byte 58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63

/* Appends the low \l bits of \v; the rest of \v is zero. Uses rdx. The rare case, a full word, is at SPILL. */
.macro PUT v, l, name
    sub r12, \l
    jb \name\()_full
    shlx rbx, rbx, \l
    or rbx, \v
\name\()_done:
.endm
.macro SPILL v, l, name
\name\()_full:
    lea rdx, [\l + r12]
    shlx rbx, rbx, rdx
    neg r12
    shrx rdx, \v, r12
    or rbx, rdx
    mov [r13], rbx
    add r13, 8
    mov rbx, \v
    neg r12
    add r12, 64
    jmp \name\()_done
.endm

/* For the value in eax: rdi its size, eax the bits that follow the code. Uses esi, edx. */
.macro SIZE
    mov esi, eax
    sar esi, 31
    mov edx, eax
    xor edx, esi
    sub edx, esi
    lzcnt edx, edx
    mov edi, 32
    sub edi, edx
    add eax, esi
    bzhi eax, eax, edi
.endm

KERNEL ti_x86_pack
    ENTER
    sub rsp, 80
    mov [rsp], rbx
    mov [rsp + 8], r12
    mov [rsp + 16], r13
    mov [rsp + 24], r14
    mov [rsp + 32], r15
    mov [rsp + 40], rdi
    mov [rsp + 48], rsi
    mov [rsp + 56], rdx
    mov [rsp + 64], r8
    mov rbx, [rdx]
    mov r12d, 64
    sub r12, [rdx + 8]
    xor eax, eax
    shrx rbx, rbx, r12
    cmp r12, 64
    cmove rbx, rax
    mov rax, [rdx + 16]
    lea r13, [r8 + rax * 8]
    mov rax, [rdx + 32]
    lea rax, [rdx + rax * 8]
    mov [rsp + 72], rax
    cmp qword ptr [rdx + 24], 0
    je 9f
    .p2align 4
1:
    lea r8, [rdx + 64]
2:  /* A block: r8 has where it is, how far its next one is, its tables, its component's last average. */
    mov rax, [r8]
    mov rsi, [r8 + 8]
    add rsi, rax
    mov [r8], rsi
    mov rsi, [rsp + 48]
    mov r10, [rsi + rax * 8]
    shl rax, 7
    mov r14, [rsp + 40]
    add r14, rax
    mov r9d, [r8 + 20]
    lea r15, [rcx + r9 * 4]
    mov r9, [r8 + 24]
    lea r9, [rdx + r9 * 8]
    movsx esi, word ptr [r14]
    mov eax, esi
    sub eax, [r9]
    mov [r9], esi
    SIZE
    mov r9d, [r8 + 16]
    add r9, rdi
    mov r9d, [rcx + r9 * 4]
    mov edi, r9d
    and edi, 31
    shr r9d, 5
    or rax, r9
    PUT rax, rdi, average
    and r10, -2
    mov r11d, 1
    jz 5f
    .p2align 5
3:  /* A coefficient: r10 has a bit for each one left, r11 is one past the last. */
    tzcnt r9, r10
    blsr r10, r10
    lea rax, [rip + NATURAL]
    movzx eax, byte ptr [rax + r9]
    movsx eax, word ptr [r14 + rax * 2]
    mov rsi, r11
    lea r11, [r9 + 1]
    sub r9, rsi
    cmp r9d, 15
    ja 6f
4:
    shl r9d, 4
    SIZE
    add r9d, edi
    mov r9d, [r15 + r9 * 4]
    mov edi, r9d
    and edi, 31
    shr r9d, 5
    or rax, r9
    PUT rax, rdi, value
    test r10, r10
    jnz 3b
    cmp r11d, 64
    je 7f
5:  /* The end of the block. */
    mov eax, [r15]
    mov edi, eax
    and edi, 31
    shr eax, 5
    PUT rax, rdi, last
7:
    mov rdx, [rsp + 56]
    add r8, 32
    cmp r8, [rsp + 72]
    jb 2b
    dec qword ptr [rdx + 24]
    jnz 1b

9:  /* Back to bits at the top of the word, and never a full one. */
    mov eax, 64
    sub rax, r12
    shlx rbx, rbx, r12
    test r12, r12
    jnz 91f
    mov [r13], rbx
    add r13, 8
    xor eax, eax
    xor ebx, ebx
91: xor esi, esi
    test rax, rax
    cmovz rbx, rsi
    mov [rdx], rbx
    mov [rdx + 8], rax
    sub r13, [rsp + 64]
    shr r13, 3
    mov [rdx + 16], r13
    mov rbx, [rsp]
    mov r12, [rsp + 8]
    mov r13, [rsp + 16]
    mov r14, [rsp + 24]
    mov r15, [rsp + 32]
    LEAVE_KERNEL

6:  /* Sixteen zeros at a time. */
    mov esi, [r15 + 0xf0 * 4]
    mov edi, esi
    and edi, 31
    shr esi, 5
    PUT rsi, rdi, zeros
    sub r9d, 16
    cmp r9d, 15
    ja 6b
    jmp 4b

    SPILL rax, rdi, average
    SPILL rax, rdi, value
    SPILL rax, rdi, last
    SPILL rsi, rdi, zeros

#else
NOT_HERE ti_x86_pack
#endif
