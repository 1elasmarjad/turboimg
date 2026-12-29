/* From coefficient words to dequantised blocks, queued for the inverse DCT.
 *
 *   uint64_t ti_x86_fill(const uint32_t *words, uint64_t *run, const int32_t *tabs, int16_t *blks,
 *                        uint64_t *queues, uint8_t *planes);
 *
 * The Blood twin is `fill_twin` in core/codecs/jpeg/batch.blood, which describes the arguments. Hand-written
 * because this runs once per coefficient: LLVM spills the tables' addresses and reloads them for each.
 */
#include "abi.inc"
#if defined(__x86_64__)

.set Q_SIZE, 1600
.set Q_AT, 536
.set Q_STRIDE, 1064

KERNEL ti_x86_fill
    ENTER
    sub rsp, 64
    mov [rsp], rbx
    mov [rsp + 8], r12
    mov [rsp + 16], r13
    mov [rsp + 24], r14
    mov [rsp + 32], r15
    mov [rsp + 40], rdi
    mov rax, [rsi + 32]
    lea rax, [rsi + rax * 8]
    mov [rsp + 48], rax
    mov rax, [rsi]
    lea rdi, [rdi + rax * 4]
    mov rbx, [rsi + 40]
    shl rbx, 7
    add rbx, rcx
    vpxor xmm5, xmm5, xmm5
    .p2align 5
1:  /* An MCU. Stop when there are none, the blocks might not fit, or the words run out. */
    cmp qword ptr [rsi + 8], 0
    je 9f
    mov rax, rbx
    sub rax, rcx
    shr rax, 7
    cmp rax, [rsi + 48]
    ja 9f
    mov rax, rdi
    sub rax, [rsp + 40]
    shr rax, 2
    cmp rax, [rsi + 24]
    ja 9f
    lea r14, [rsi + 64]
    .p2align 4
2:  /* A block: average << 16 | count, then its words, padded to a multiple of four. */
    mov eax, [rdi]
    movzx r15d, ax
    sar eax, 16
    mov r10, [rsi + 16]
    cmp r10, [r14 + 48]
    jae 7f
    add eax, [r14 + 32]
    movsx eax, ax
    imul eax, [r14 + 40]
    cmp dword ptr [r14 + 44], 1
    je 51f
    test r15d, r15d
    jz 5f
3:
    vmovdqu [rbx], ymm5
    vmovdqu [rbx + 32], ymm5
    vmovdqu [rbx + 64], ymm5
    vmovdqu [rbx + 96], ymm5
    mov [rbx], ax
    mov r13, [r14 + 24]
    lea r13, [rdx + r13 * 4]
    xor r12d, r12d
    add r15d, 3
    shr r15d, 2
    jz 6f
    .p2align 4
4:
    .irp o, 4, 8, 12, 16
    movzx r10d, byte ptr [rdi + \o]
    movsx eax, word ptr [rdi + \o + 2]
    movzx r11d, byte ptr [rdx + 2048 + r10]
    imul eax, [r13 + r10 * 4]
    or r12d, r11d
    mov [rbx + r11 * 2], ax
    .endr
    add rdi, 16
    dec r15d
    jnz 4b
6:  /* Queue 0 or 1 for whole blocks, by whether it has values past the first four rows and columns. */
    xor eax, eax
    test r12d, 0x24
    setz al
    and eax, [r14 + 60]
    add eax, [r14 + 56]
    imul eax, eax, Q_SIZE
    lea r10, [r8 + rax]
    mov r11, [r10]
    mov rax, rbx
    sub rax, rcx
    shr rax, 1
    mov [r10 + r11 * 8 + 8], rax
    mov rax, [r14]
    mov [r10 + r11 * 8 + Q_AT], rax
    mov rax, [r14 + 16]
    mov [r10 + r11 * 8 + Q_STRIDE], rax
    inc r11
    mov [r10], r11
    sub rbx, -128
    add rdi, 4
8:  /* On to the next block's place. */
    mov rax, [r14 + 8]
    add [r14], rax
    add r14, 64
    cmp r14, [rsp + 48]
    jb 2b
    inc qword ptr [rsi + 16]
    dec qword ptr [rsi + 8]
    jmp 1b

7:  /* Not wanted, or past the image's edge. */
    add r15d, 3
    and r15d, -4
    lea rdi, [rdi + r15 * 4 + 4]
    jmp 8b

5:  /* One value for the whole block, unless it is so large that libjpeg's 16-bit shift wraps. */
    movsx r10d, ax
    lea r11d, [r10 * 4]
    movsx r12d, r11w
    cmp r12d, r11d
    jne 3b
    add r11d, 16
    sar r11d, 5
    xor r10d, r10d
    add r11d, 128
    cmovs r11d, r10d
    mov r10d, 255
    cmp r11d, r10d
    cmovg r11d, r10d
    mov r10, 0x0101010101010101
    imul r11, r10
    mov r10, [r14]
    add r10, r9
    mov rax, [r14 + 16]
    cmp dword ptr [r14 + 44], 4
    je 54f
    jb 52f
    lea r12, [rax + rax * 2]
    mov [r10], r11
    mov [r10 + rax], r11
    mov [r10 + rax * 2], r11
    mov [r10 + r12], r11
    lea r10, [r10 + rax * 4]
    mov [r10], r11
    mov [r10 + rax], r11
    mov [r10 + rax * 2], r11
    mov [r10 + r12], r11
    add rdi, 4
    jmp 8b
54: lea r12, [rax + rax * 2]
    mov [r10], r11d
    mov [r10 + rax], r11d
    mov [r10 + rax * 2], r11d
    mov [r10 + r12], r11d
    add rdi, 4
    jmp 8b
52: mov [r10], r11w
    mov [r10 + rax], r11w
    add rdi, 4
    jmp 8b

51: /* One sample, from the average alone. Too large a value wraps round in libjpeg's table of 1024. */
    add eax, 4
    shl eax, 19
    sar eax, 22
    xor r10d, r10d
    add eax, 128
    cmovs eax, r10d
    mov r10d, 255
    cmp eax, r10d
    cmovg eax, r10d
    mov r10, [r14]
    mov [r9 + r10], al
    jmp 7b

9:
    sub rdi, [rsp + 40]
    shr rdi, 2
    mov [rsi], rdi
    sub rbx, rcx
    shr rbx, 7
    mov [rsi + 40], rbx
    mov rbx, [rsp]
    mov r12, [rsp + 8]
    mov r13, [rsp + 16]
    mov r14, [rsp + 24]
    mov r15, [rsp + 32]
    LEAVE_KERNEL

#else
NOT_HERE ti_x86_fill
#endif
