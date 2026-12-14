/* SPDX-License-Identifier: GPL-2.0-only */
/* Integer-only bootstrap memcpy: SC-03E enters with CP10/11 disabled.
 * Use word accesses only when both pointers are aligned. Byte copies
 * handle all other alignments and the tail without reading past src.
 */
#include "asmdefs.h"

	.syntax unified
	.arm
	.text

ENTRY(__memcpy_arm)
	mov	ip, r0		/* Keep the original destination as the result. */
	cmp	r2, #0
	bxeq	lr
	orr	r3, r0, r1
	tst	r3, #3
	bne	2f
1:
	cmp	r2, #4
	blo	2f
	ldr	r3, [r1], #4
	str	r3, [ip], #4
	sub	r2, r2, #4
	b	1b
2:
	cmp	r2, #0
	bxeq	lr
3:
	ldrb	r3, [r1], #1
	strb	r3, [ip], #1
	subs	r2, r2, #1
	bne	3b
	bx	lr
END(__memcpy_arm)

	.section .note.GNU-stack,"",%progbits
