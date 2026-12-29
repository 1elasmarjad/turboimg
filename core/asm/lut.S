/* 256-entry byte look-ups, 32 bytes at a time.
 *
 *   uint64_t ti_x86_lut(const uint8_t *src, uint8_t *dst, uint64_t blocks, const uint8_t *tables);
 *
 * vpshufb looks up 16 entries and gives 0 where the index has its top bit set. Row k holds entries
 * 16k to 16k+15 XORed with row k-1's. Taking 16 off the index with signed saturation after each row
 * turns it negative, and keeps it so, once the right row has passed: the XOR of the rows seen is then the
 * entry. Rows 0-7 start from the byte itself, rows 8-15 from the byte with its top bit flipped.
 *
 * `tables` is 16 rows of 32 bytes (each 16 twice), then three masks:
 * the result is (entry & m0) ^ (byte & m1) ^ m2. `src` and `dst` may be the same.
 */
#include "abi.inc"
#if defined(__x86_64__)

.macro ROW k
    vmovdqu ymm4, [rcx + 32 * \k]
    vpshufb ymm4, ymm4, ymm1
    vpxor ymm2, ymm2, ymm4
.endm

KERNEL ti_x86_lut
    ENTER
    test rdx, rdx
    jz 2f
    mov eax, 0x10101010
    vmovd xmm5, eax
    vpbroadcastd ymm5, xmm5
    vpsllw ymm3, ymm5, 3
    vmovdqu ymm6, [rcx + 512]
    vmovdqu ymm7, [rcx + 544]
    vmovdqu ymm8, [rcx + 576]
    .p2align 5
1:
    vmovdqu ymm1, [rdi]
    vpxor ymm9, ymm1, ymm3
    vpand ymm0, ymm1, ymm7
    vpxor ymm10, ymm0, ymm8
    vpxor ymm2, ymm2, ymm2
    ROW 0
    .irp k, 1, 2, 3, 4, 5, 6, 7
    vpsubsb ymm1, ymm1, ymm5
    ROW \k
    .endr
    vmovdqa ymm1, ymm9
    ROW 8
    .irp k, 9, 10, 11, 12, 13, 14, 15
    vpsubsb ymm1, ymm1, ymm5
    ROW \k
    .endr
    vpand ymm2, ymm2, ymm6
    vpxor ymm2, ymm2, ymm10
    vmovdqu [rsi], ymm2
    add rdi, 32
    add rsi, 32
    dec rdx
    jnz 1b
2:
    LEAVE_KERNEL

#else
NOT_HERE ti_x86_lut
#endif
