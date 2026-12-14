/* SPDX-License-Identifier: GPL-2.0-only */
/* Pure-integer ARM EABI division helpers so soft-float uniLoader links cleanly
 * with hard-float arm-linux-gnueabihf toolchains without pulling VFP libgcc. */
#include <stdint.h>

uint32_t __aeabi_uidiv(uint32_t n, uint32_t d)
{
	uint32_t q = 0, r = 0;
	if (!d)
		return 0;
	for (int i = 31; i >= 0; i--) {
		r = (r << 1) | ((n >> i) & 1U);
		if (r >= d) {
			r -= d;
			q |= (1U << i);
		}
	}
	return q;
}

uint64_t __aeabi_uidivmod(uint32_t n, uint32_t d)
{
	uint32_t q = 0, r = 0;
	if (!d)
		return 0;
	for (int i = 31; i >= 0; i--) {
		r = (r << 1) | ((n >> i) & 1U);
		if (r >= d) {
			r -= d;
			q |= (1U << i);
		}
	}
	return ((uint64_t)r << 32) | q;
}

int32_t __aeabi_idiv(int32_t n, int32_t d)
{
	int neg = (n < 0) ^ (d < 0);
	uint32_t un = n < 0 ? (uint32_t)(-(int64_t)n) : (uint32_t)n;
	uint32_t ud = d < 0 ? (uint32_t)(-(int64_t)d) : (uint32_t)d;
	uint32_t q = __aeabi_uidiv(un, ud);
	return neg ? -(int32_t)q : (int32_t)q;
}

uint64_t __aeabi_idivmod(int32_t n, int32_t d)
{
	int32_t q = __aeabi_idiv(n, d);
	int32_t r = n - q * d;
	return ((uint64_t)(uint32_t)r << 32) | (uint32_t)q;
}

struct uldivmod_ret {
	uint64_t q;
	uint64_t r;
};

static struct uldivmod_ret udivmod64(uint64_t n, uint64_t d)
{
	struct uldivmod_ret res = {0, 0};
	if (!d)
		return res;
	for (int i = 63; i >= 0; i--) {
		res.r = (res.r << 1) | ((n >> i) & 1ULL);
		if (res.r >= d) {
			res.r -= d;
			res.q |= (1ULL << i);
		}
	}
	return res;
}

/* EABI returns quotient in r0:r1 and remainder in r2:r3. */
void __attribute__((naked)) __aeabi_uldivmod(void)
{
	__asm__ __volatile__(
		"push {r4, lr}\n\t"
		"sub sp, sp, #16\n\t"
		"mov r4, sp\n\t"
		"push {r2, r3}\n\t"
		"mov r3, r1\n\t"
		"mov r2, r0\n\t"
		"mov r0, r4\n\t"
		"bl udivmod64_helper\n\t"
		"add sp, sp, #8\n\t"
		"ldm sp, {r0, r1, r2, r3}\n\t"
		"add sp, sp, #16\n\t"
		"pop {r4, pc}\n\t"
	);
}

void udivmod64_helper(struct uldivmod_ret *out, uint32_t dummy, uint64_t n, uint64_t d)
{
	(void)dummy;
	*out = udivmod64(n, d);
}
