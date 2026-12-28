/* Word-matrix helpers shared by the two DCTs. */
#if defined(__x86_64__)

/* Transposes 8x8 words in each half of ymm0-ymm7. */
.macro TURN
    vpunpcklwd ymm8, ymm0, ymm1
    vpunpckhwd ymm9, ymm0, ymm1
    vpunpcklwd ymm10, ymm2, ymm3
    vpunpckhwd ymm11, ymm2, ymm3
    vpunpcklwd ymm12, ymm4, ymm5
    vpunpckhwd ymm13, ymm4, ymm5
    vpunpcklwd ymm14, ymm6, ymm7
    vpunpckhwd ymm7, ymm6, ymm7
    vpunpckldq ymm0, ymm8, ymm10
    vpunpckhdq ymm1, ymm8, ymm10
    vpunpckldq ymm2, ymm9, ymm11
    vpunpckhdq ymm3, ymm9, ymm11
    vpunpckldq ymm4, ymm12, ymm14
    vpunpckhdq ymm5, ymm12, ymm14
    vpunpckldq ymm6, ymm13, ymm7
    vpunpckhdq ymm7, ymm13, ymm7
    vpunpcklqdq ymm8, ymm0, ymm4
    vpunpckhqdq ymm9, ymm0, ymm4
    vpunpcklqdq ymm10, ymm1, ymm5
    vpunpckhqdq ymm11, ymm1, ymm5
    vpunpcklqdq ymm12, ymm2, ymm6
    vpunpckhqdq ymm13, ymm2, ymm6
    vpunpcklqdq ymm14, ymm3, ymm7
    vpunpckhqdq ymm7, ymm3, ymm7
    vmovdqa ymm0, ymm8
    vmovdqa ymm1, ymm9
    vmovdqa ymm2, ymm10
    vmovdqa ymm3, ymm11
    vmovdqa ymm4, ymm12
    vmovdqa ymm5, ymm13
    vmovdqa ymm6, ymm14
.endm

#endif
