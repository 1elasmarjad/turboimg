/* The byte resampling loops for CPUs with AVX-VNNI (Intel since 2021, AMD Zen 5).
 *
 * vpdpbusd multiplies four pixels by four signed bytes and adds them to a 32-bit sum in one step.
 * Blood only reaches it through AVX-512, which most of these CPUs lack, hence assembly. A weight is
 * split into one to three signed bytes ("digits"), so the sums stay exact and the bytes written are
 * the ones core/ops/resample_{horizontal,vertical}.blood write. tests/oracle/test_resample.py runs both.
 *
 * Callers check every bound first (core/ops/resample_vnni.blood). Both functions take
 *   (src, windows or rows, words, dst, shape)
 * where shape holds the 64-bit fields below. Same body for System V and Win64: ENTER moves the
 * arguments into the System V registers and saves what Win64 callers expect kept.
 */
#if defined(__APPLE__)
#define SYM(x) _##x
#else
#define SYM(x) x
#endif

#if defined(__x86_64__)

#define SHAPE_A 0
#define SHAPE_B 8
#define SHAPE_DA 16
#define SHAPE_DB 24
#define SHAPE_N 32
#define SHAPE_GROUPS 40
#define SHAPE_DIGITS 48
#define SHAPE_KEEP 56
#define SHAPE_SHIFT 64
#define SHAPE_ROUND 72

    .intel_syntax noprefix

.macro FUNC name
    .p2align 5
    .globl \name
#if defined(__ELF__)
    .hidden \name
    .type \name, @function
#endif
\name:
.endm

.macro ENTER
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
#if defined(_WIN64)
    push rdi
    push rsi
    sub rsp, 168
    vmovups [rsp], xmm6
    vmovups [rsp + 16], xmm7
    vmovups [rsp + 32], xmm8
    vmovups [rsp + 48], xmm9
    vmovups [rsp + 64], xmm10
    vmovups [rsp + 80], xmm11
    vmovups [rsp + 96], xmm12
    vmovups [rsp + 112], xmm13
    vmovups [rsp + 128], xmm14
    vmovups [rsp + 144], xmm15
    mov rdi, rcx
    mov rsi, rdx
    mov rdx, r8
    mov rcx, r9
    mov r8, [rsp + 168 + 64 + 40]
#endif
.endm

.macro LEAVE
    vzeroupper
#if defined(_WIN64)
    vmovups xmm6, [rsp]
    vmovups xmm7, [rsp + 16]
    vmovups xmm8, [rsp + 32]
    vmovups xmm9, [rsp + 48]
    vmovups xmm10, [rsp + 64]
    vmovups xmm11, [rsp + 80]
    vmovups xmm12, [rsp + 96]
    vmovups xmm13, [rsp + 112]
    vmovups xmm14, [rsp + 128]
    vmovups xmm15, [rsp + 144]
    add rsp, 168
    pop rsi
    pop rdi
#endif
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret
.endm

/* Joins the digit sums in a, b, c into finished 32-bit values in out. */
.macro FINISH out, a, b, c, D
.if \D == 3
    vpslld \c, \c, 8
    vpaddd \b, \b, \c
.endif
.if \D > 1
    vpslld \b, \b, 8
    vpaddd \a, \a, \b
.endif
    vpsravd \out, \a, ymm13
.endm

/* ---- Horizontal: four pixels of each of two rows at a time, one row per vector half. ---- */

.macro QUAD at, w, D
    vmovdqu xmm7, [r12 + \at]
    vinserti128 ymm7, ymm7, [r12 + r11 + \at], 1
    vpshufb ymm7, ymm7, ymm15
    vpbroadcastd ymm8, [r13 + \w]
    {vex} vpdpbusd ymm4, ymm7, ymm8
.if \D > 1
    vpbroadcastd ymm8, [r13 + \w + 4]
    {vex} vpdpbusd ymm5, ymm7, ymm8
.endif
.if \D > 2
    vpbroadcastd ymm8, [r13 + \w + 8]
    {vex} vpdpbusd ymm6, ymm7, ymm8
.endif
.endm

/* Output pixel `slot` of the current four. G is the number of quads, 0 for "as many as rbx says". */
.macro PIXEL out, slot, D, G
    mov r12d, [rsi + 8 * \slot]
    mov r13d, [rsi + 8 * \slot + 4]
    lea r12, [rdi + r12 * 4]
    lea r13, [rdx + r13 * 4]
    vmovdqa ymm4, ymm14
.if \D > 1
    vpxor xmm5, xmm5, xmm5
.endif
.if \D > 2
    vpxor xmm6, xmm6, xmm6
.endif
.if \G == 0
    mov r14, rbx
7:
    QUAD 0, 0, \D
    add r12, 16
    add r13, 4 * \D
    dec r14
    jnz 7b
.else
    QUAD 0, 0, \D
.if \G > 1
    QUAD 16, 4*\D, \D
.endif
.if \G > 2
    QUAD 32, 8*\D, \D
.endif
.if \G > 3
    QUAD 48, 12*\D, \D
.endif
.endif
    FINISH \out, ymm4, ymm5, ymm6, \D
.endm

.macro SQUEEZE D, G
    .p2align 5
8:
    PIXEL ymm0, 0, \D, \G
    PIXEL ymm1, 1, \D, \G
    PIXEL ymm2, 2, \D, \G
    PIXEL ymm3, 3, \D, \G
    vpackssdw ymm0, ymm0, ymm1
    vpackssdw ymm2, ymm2, ymm3
    vpackuswb ymm0, ymm0, ymm2
    vpand ymm0, ymm0, ymm12
    vmovdqu [rcx], xmm0
    vextracti128 [rcx + r9], ymm0, 1
    /* The last step backs up so that it covers the last four pixels. */
    add rsi, 32
    add rcx, 16
    sub r10, 4
    jz 9f
    cmp r10, 4
    jae 8b
    lea rsi, [rsi + r10 * 8 - 32]
    lea rcx, [rcx + r10 * 4 - 16]
    mov r10d, 4
    jmp 8b
9:
    LEAVE
.endm

.macro SQUEEZE_BY_SIZE D
    cmp rbx, 1
    je 1f
    cmp rbx, 2
    je 2f
    cmp rbx, 3
    je 3f
    cmp rbx, 4
    je 4f
    SQUEEZE \D, 0
1:
    SQUEEZE \D, 1
2:
    SQUEEZE \D, 2
3:
    SQUEEZE \D, 3
4:
    SQUEEZE \D, 4
.endm

    .text
/* Row a in rdi and b at rdi + r11, outputs at rcx and rcx + r9, r10 outputs, rbx groups, rax digits. */
.macro LOAD_ROWS
    add rdi, [r8 + SHAPE_A]
    mov r11, [r8 + SHAPE_B]
    sub r11, [r8 + SHAPE_A]
    add rcx, [r8 + SHAPE_DA]
    mov r9, [r8 + SHAPE_DB]
    sub r9, [r8 + SHAPE_DA]
    mov r10, [r8 + SHAPE_N]
    mov rbx, [r8 + SHAPE_GROUPS]
    mov rax, [r8 + SHAPE_DIGITS]
    vpbroadcastd ymm12, [r8 + SHAPE_KEEP]
    vpbroadcastd ymm13, [r8 + SHAPE_SHIFT]
    vpbroadcastd ymm14, [r8 + SHAPE_ROUND]
.endm

FUNC SYM(tiasm_squeeze)
    ENTER
    LOAD_ROWS
    vbroadcasti128 ymm15, [rip + by_channel]
    cmp rax, 1
    je 10f
    cmp rax, 2
    je 20f
    SQUEEZE_BY_SIZE 3
10:
    SQUEEZE_BY_SIZE 1
20:
    SQUEEZE_BY_SIZE 2

/* ---- Horizontal, one byte a pixel: 16 taps give four partial sums, which are added up for four
 * outputs together. ---- */

.macro TAPS16 at, w, D
    vmovdqu xmm7, [r12 + \at]
    vinserti128 ymm7, ymm7, [r12 + r11 + \at], 1
    vbroadcasti128 ymm8, [r13 + \w]
    {vex} vpdpbusd ymm4, ymm7, ymm8
.if \D > 1
    vbroadcasti128 ymm8, [r13 + \w + 16]
    {vex} vpdpbusd ymm5, ymm7, ymm8
.endif
.if \D > 2
    vbroadcasti128 ymm8, [r13 + \w + 32]
    {vex} vpdpbusd ymm6, ymm7, ymm8
.endif
.endm

/* The partial sums of output `slot`. G is the number of 16-tap blocks, 0 for "as many as rbx says". */
.macro PARTIAL out, slot, D, G
    mov r12d, [rsi + 8 * \slot]
    mov r13d, [rsi + 8 * \slot + 4]
    add r12, rdi
    lea r13, [rdx + r13 * 4]
    vpxor xmm4, xmm4, xmm4
.if \D > 1
    vpxor xmm5, xmm5, xmm5
.endif
.if \D > 2
    vpxor xmm6, xmm6, xmm6
.endif
.if \G == 0
    mov r14, rbx
7:
    TAPS16 0, 0, \D
    add r12, 16
    add r13, 16 * \D
    dec r14
    jnz 7b
.else
    TAPS16 0, 0, \D
.if \G > 1
    TAPS16 16, 16*\D, \D
.endif
.endif
.if \D == 3
    vpslld ymm6, ymm6, 8
    vpaddd ymm5, ymm5, ymm6
.endif
.if \D > 1
    vpslld ymm5, ymm5, 8
    vpaddd ymm4, ymm4, ymm5
.endif
    vmovdqa \out, ymm4
.endm

.macro FOUR out, s0, s1, s2, s3, D, G
    PARTIAL ymm0, \s0, \D, \G
    PARTIAL ymm1, \s1, \D, \G
    PARTIAL ymm2, \s2, \D, \G
    PARTIAL ymm3, \s3, \D, \G
    vphaddd ymm0, ymm0, ymm1
    vphaddd ymm2, ymm2, ymm3
    vphaddd ymm0, ymm0, ymm2
    vpaddd ymm0, ymm0, ymm14
    vpsravd \out, ymm0, ymm13
.endm

.macro SQUEEZE1 D, G
    .p2align 5
8:
    FOUR ymm9, 0, 1, 2, 3, \D, \G
    FOUR ymm0, 4, 5, 6, 7, \D, \G
    vpackssdw ymm0, ymm9, ymm0
    vpackuswb ymm0, ymm0, ymm0
    vextracti128 xmm1, ymm0, 1
    vmovq [rcx], xmm0
    vmovq [rcx + r9], xmm1
    /* As in SQUEEZE, the last step backs up. */
    add rsi, 64
    add rcx, 8
    sub r10, 8
    jz 9f
    cmp r10, 8
    jae 8b
    lea rsi, [rsi + r10 * 8 - 64]
    lea rcx, [rcx + r10 - 8]
    mov r10d, 8
    jmp 8b
9:
    LEAVE
.endm

.macro SQUEEZE1_BY_SIZE D
    cmp rbx, 1
    je 1f
    cmp rbx, 2
    je 2f
    SQUEEZE1 \D, 0
1:
    SQUEEZE1 \D, 1
2:
    SQUEEZE1 \D, 2
.endm

FUNC SYM(tiasm_squeeze1)
    ENTER
    LOAD_ROWS
    cmp rax, 1
    je 10f
    cmp rax, 2
    je 20f
    SQUEEZE1_BY_SIZE 3
10:
    SQUEEZE1_BY_SIZE 1
20:
    SQUEEZE1_BY_SIZE 2

/* ---- Vertical: 32 bytes at a time, in two halves of 16 so that the sums fit in registers. ---- */

/* Adds four rows. `side` is l or h: which 8 bytes of every 16. */
.macro ROWS side, a, b, c, d, w, D
    vmovdqu ymm10, \a
    vpunpck\side\()bw ymm10, ymm10, \b
    vmovdqu ymm11, \c
    vpunpck\side\()bw ymm11, ymm11, \d
    vpunpcklwd ymm3, ymm10, ymm11
    vpunpckhwd ymm10, ymm10, ymm11
    vpbroadcastd ymm11, [\w]
    {vex} vpdpbusd ymm4, ymm3, ymm11
    {vex} vpdpbusd ymm7, ymm10, ymm11
.if \D > 1
    vpbroadcastd ymm11, [\w + 4]
    {vex} vpdpbusd ymm5, ymm3, ymm11
    {vex} vpdpbusd ymm8, ymm10, ymm11
.endif
.if \D > 2
    vpbroadcastd ymm11, [\w + 8]
    {vex} vpdpbusd ymm6, ymm3, ymm11
    {vex} vpdpbusd ymm9, ymm10, ymm11
.endif
.endm

.macro HALF out, side, D, G
    vmovdqa ymm4, ymm14
    vmovdqa ymm7, ymm14
.if \D > 1
    vpxor xmm5, xmm5, xmm5
    vpxor xmm8, xmm8, xmm8
.endif
.if \D > 2
    vpxor xmm6, xmm6, xmm6
    vpxor xmm9, xmm9, xmm9
.endif
.if \G == 0
    lea r8, [rdi + rax]
    mov r9, rdx
    mov r10, rsi
    mov r11, [rsp]
7:
    mov r12, r8
    add r12, [r10]
    mov r13, r8
    add r13, [r10 + 8]
    mov r14, r8
    add r14, [r10 + 16]
    mov r15, r8
    add r15, [r10 + 24]
    ROWS \side, [r12], [r13], [r14], [r15], r9, \D
    add r10, 32
    add r9, 4 * \D
    dec r11
    jnz 7b
.else
    ROWS \side, [r8+rax], [r9+rax], [r10+rax], [r11+rax], rdx, \D
.if \G > 1
    ROWS \side, [r12+rax], [r13+rax], [r14+rax], [r15+rax], rdx+4*\D, \D
.endif
.endif
    FINISH ymm4, ymm4, ymm5, ymm6, \D
    FINISH ymm7, ymm7, ymm8, ymm9, \D
    vpackssdw \out, ymm4, ymm7
.endm

/* rax is the position, rbx the last one, rbp the next, chosen so that the loads are aligned from the
 * second step on when rows are a multiple of 32 bytes apart. It stays a multiple of 4, for the sake of
 * the mask in ymm12. The steps at both ends overlap their neighbours. */
.macro BLEND D, G
    .p2align 5
8:
    HALF ymm0, l, \D, \G
    HALF ymm1, h, \D, \G
    vpackuswb ymm0, ymm0, ymm1
    vpand ymm0, ymm0, ymm12
    vmovdqu [rcx + rax], ymm0
    cmp rax, rbx
    jae 9f
    mov rax, rbp
    add rbp, 32
    cmp rax, rbx
    cmova rax, rbx
    jmp 8b
9:
    pop rax
    LEAVE
.endm

.macro BLEND_BY_SIZE D
    mov rax, [rsp]
    cmp rax, 2
    ja 3f
    mov r8, [rsi]
    mov r9, [rsi + 8]
    mov r10, [rsi + 16]
    mov r11, [rsi + 24]
    add r8, rdi
    add r9, rdi
    add r10, rdi
    add r11, rdi
    cmp rax, 1
    mov eax, 0
    je 1f
    mov r12, [rsi + 32]
    mov r13, [rsi + 40]
    mov r14, [rsi + 48]
    mov r15, [rsi + 56]
    add r12, rdi
    add r13, rdi
    add r14, rdi
    add r15, rdi
    BLEND \D, 2
1:
    BLEND \D, 1
3:
    xor eax, eax
    BLEND \D, 0
.endm

FUNC SYM(tiasm_blend)
    ENTER
    mov rbx, [r8 + SHAPE_N]
    sub rbx, 32
    mov rbp, [rsi]
    add rbp, rdi
    and rbp, 28
    neg rbp
    add rbp, 32
    vpbroadcastd ymm12, [r8 + SHAPE_KEEP]
    vpbroadcastd ymm13, [r8 + SHAPE_SHIFT]
    vpbroadcastd ymm14, [r8 + SHAPE_ROUND]
    mov rax, [r8 + SHAPE_DIGITS]
    push [r8 + SHAPE_GROUPS]
    cmp rax, 1
    je 10f
    cmp rax, 2
    je 20f
    BLEND_BY_SIZE 3
10:
    BLEND_BY_SIZE 1
20:
    BLEND_BY_SIZE 2

/* 1 when the CPU has AVX-VNNI. cpuid is slow under a hypervisor, so the answer is kept; every thread
 * would store the same one. The engine is built for AVX2, so the OS is known to save the registers. */
FUNC SYM(tiasm_has_vnni)
    movzx eax, byte ptr [rip + vnni_state]
    test eax, eax
    jz 1f
    dec eax
    ret
1:
    push rbx
    xor eax, eax
    cpuid
    cmp eax, 7
    mov r8d, 1
    jb 2f
    mov eax, 7
    xor ecx, ecx
    cpuid
    test eax, eax
    jz 2f
    mov eax, 7
    mov ecx, 1
    cpuid
    shr eax, 4
    and eax, 1
    lea r8d, [rax + 1]
2:
    mov byte ptr [rip + vnni_state], r8b
    lea eax, [r8 - 1]
    pop rbx
    ret

    .p2align 4
by_channel:
    .byte 0, 4, 8, 12, 1, 5, 9, 13, 2, 6, 10, 14, 3, 7, 11, 15

    .data
vnni_state:
    .byte 0

#elif defined(__aarch64__)

/* No such CPU: say so, and never get called for the rest. */
    .text
    .p2align 2
    .globl SYM(tiasm_has_vnni)
    .globl SYM(tiasm_squeeze)
    .globl SYM(tiasm_squeeze1)
    .globl SYM(tiasm_blend)
SYM(tiasm_has_vnni):
    mov w0, #0
    ret
SYM(tiasm_squeeze):
SYM(tiasm_squeeze1):
SYM(tiasm_blend):
    brk #1

#endif

#if defined(__ELF__)
    .section .note.GNU-stack, "", %progbits
#endif
