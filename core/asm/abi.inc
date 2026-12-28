/* Shared by every kernel here: names, sections, and one register convention.
 *
 * Kernels are written for the System V order: rdi, rsi, rdx, rcx, r8, r9. On Windows ENTER moves the Win64
 * arguments there and saves what that convention wants kept (rsi, rdi, xmm6-xmm15); LEAVE undoes it.
 * All kernels take at most six arguments, use no stack below rsp, and end with vzeroupper. They return 1.
 * On other processors NOT_HERE makes a stub that returns 0, and the caller runs its Blood twin instead.
 */
#if defined(__x86_64__)
.intel_syntax noprefix

#ifdef __APPLE__
#define SYM(n) _##n
#else
#define SYM(n) n
#endif

.macro KERNEL name
    .text
    .p2align 5
    .globl SYM(\name)
#if defined(__ELF__)
    .hidden \name
    .type \name, @function
#endif
SYM(\name):
.endm

#ifdef _WIN32
.macro ENTER
    push rbp
    mov rbp, rsp
    push rsi
    push rdi
    sub rsp, 176
    vmovups [rsp + 0], xmm6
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
    mov r8, [rbp + 48]
    mov r9, [rbp + 56]
.endm
.macro LEAVE_KERNEL
    vzeroupper
    mov eax, 1
    vmovups xmm6, [rbp - 192]
    vmovups xmm7, [rbp - 176]
    vmovups xmm8, [rbp - 160]
    vmovups xmm9, [rbp - 144]
    vmovups xmm10, [rbp - 128]
    vmovups xmm11, [rbp - 112]
    vmovups xmm12, [rbp - 96]
    vmovups xmm13, [rbp - 80]
    vmovups xmm14, [rbp - 64]
    vmovups xmm15, [rbp - 48]
    mov rsi, [rbp - 8]
    mov rdi, [rbp - 16]
    mov rsp, rbp
    pop rbp
    ret
.endm
#else
.macro ENTER
    push rbp
    mov rbp, rsp
.endm
.macro LEAVE_KERNEL
    vzeroupper
    mov eax, 1
    mov rsp, rbp
    pop rbp
    ret
.endm
#endif

/* Room for n aligned 32-byte slots at rsp. Goes after ENTER. */
.macro SLOTS n
    sub rsp, 32 * \n
    and rsp, -32
.endm

/* Eight copies of a pair of words, for vpmaddwd. */
.macro PAIR a, b
    .rept 8
    .short \a, \b
    .endr
.endm

#else
#ifdef __APPLE__
#define SYM(n) _##n
#else
#define SYM(n) n
#endif
.macro NOT_HERE name
    .text
    .p2align 2
    .globl SYM(\name)
SYM(\name):
    mov x0, #0
    ret
.endm
#endif

#if defined(__ELF__)
    .section .note.GNU-stack, "", @progbits
#endif
