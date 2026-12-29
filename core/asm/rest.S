/* Waits a moment without keeping the core's other thread from working: rounds x PAUSE. */
#include "abi.inc"
#if defined(__x86_64__)
KERNEL ti_x86_rest
    ENTER
1:  pause
    dec rdi
    jnz 1b
    LEAVE_KERNEL
#else
NOT_HERE ti_x86_rest
#endif
