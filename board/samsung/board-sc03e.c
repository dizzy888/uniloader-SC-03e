/* SPDX-License-Identifier: GPL-2.0 */
/*
 * Samsung Galaxy S III alpha (NTT docomo SC-03E, m3/midas) board support
 * for uniLoader.  Exynos 4412, 2 GiB, 720x1280 s6e8aa0 HD Super AMOLED on
 * FIMD0 -> MIPI-DSIM0.  Mirrors the GT-I9100 board contract (boot-source,
 * previous-boot forensics, CDC ACM console, ATAG revision) so the shared
 * XNU Wave 1..53B kernel sees the same handoff on both phones.
 *
 * Display: adopt-don't-drive.  S-Boot leaves FIMD scanning its logo buffer
 * (s3cfb.bootloaderfb=0x5ec00000) in continuous RGB video mode over DSI.
 * We pick the enabled FIMD window with the largest OSD and draw into its
 * buffer.  We NEVER write the I80 trigger (0x11C001A4), never touch DSIM,
 * never disable S-Boot's scanning window and never run LD9040 SPI code.
 */

#include <board.h>
#include <util.h>
#include <stdint.h>
#include <string.h>
#include <drivers/framework.h>
#include <lib/simplefb.h>
#include <lib/debug.h>
#include <soc/exynos4412.h>

#if defined(CONFIG_EXYNOS_CDCACM4210)
extern int usbcdc4210_init(void);
#endif

#ifndef CONFIG_XNU_FB_BASE
#define CONFIG_XNU_FB_BASE	EXYNOS4412_FB_PHYS
#endif

#define FIMD		EXYNOS4412_FIMD0_BASE
#define FB_WIDTH	EXYNOS4412_FB_WIDTH
#define FB_HEIGHT	EXYNOS4412_FB_HEIGHT

static struct video_info sc03e_fb = {
	.format = FB_FORMAT_ARGB8888,
	.width = FB_WIDTH,
	.height = FB_HEIGHT,
	.stride = 4,
	.address = (void *)CONFIG_XNU_FB_BASE
};

/* Published for diagnostics: which FIMD window S-Boot was scanning. */
int sc03e_fimd_window = -1;
uint32_t sc03e_fimd_wincon;

extern unsigned int boot_reg_r0, boot_reg_r1, boot_reg_r2;

/* Shared board contract name kept for the common loader/kernel code. */
int i9100_is_real_hardware(void)
{
	volatile uint32_t *atag = (volatile uint32_t *)0x40000100;

	if (atag[1] == 0x54410001)
		return 1;
	if (boot_reg_r1 != 0 || boot_reg_r2 != 0)
		return 1;
	return 0;
}

#include <main/i9100-previous-boot.h>
#include <main/i9100-boot-source.h>
struct I9100PreviousBoot i9100_previous_boot;
struct I9100BootSource i9100_boot_source;

/* SC-03E S-Boot has no I9100 SBL2 mode cell at 0x4d5ed924; record only
 * the registers and PMU INFORM2/3 reboot-mode words (sec-reboot.c). */
void i9100_capture_boot_source(void)
{
	memset(&i9100_boot_source, 0, sizeof(i9100_boot_source));
	i9100_boot_source.magic = I9100_BOOT_SOURCE_MAGIC;
	i9100_boot_source.version = 1;
	i9100_boot_source.r1 = boot_reg_r1;
	i9100_boot_source.r2 = boot_reg_r2;
	i9100_boot_source.sboot_mode = 0xffffffffU;
	if (!i9100_is_real_hardware())
		return;
	i9100_boot_source.inform2 = readl((void *)EXYNOS4412_PMU_INFORM2);
	i9100_boot_source.inform3 = readl((void *)EXYNOS4412_PMU_INFORM3);
	i9100_boot_source.flags = 1;
}

static void sc03e_adopt_scanout(void)
{
	uint32_t vidcon0 = readl((void *)(FIMD + EXYNOS4412_FIMD_VIDCON0));
	uint32_t fb_pa = CONFIG_XNU_FB_BASE;
	uint32_t best_area = 0;
	int w;

	printk(KERN_INFO, "sc03e: fimd VIDCON0=%08x VIDTCON2=%08x\n", vidcon0,
	       readl((void *)(FIMD + EXYNOS4412_FIMD_VIDTCON2)));
	if (!(vidcon0 & (EXYNOS4412_FIMD_VIDCON0_ENVID |
			 EXYNOS4412_FIMD_VIDCON0_ENVID_F)))
		goto out;
	for (w = 0; w < 5; w++) {
		uint32_t wc = readl((void *)(FIMD + EXYNOS4412_FIMD_WINCON(w)));
		uint32_t osdb = readl((void *)(FIMD + EXYNOS4412_FIMD_VIDOSDB(w)));
		uint32_t add = readl((void *)(FIMD + EXYNOS4412_FIMD_VIDWADD0B0(w)));
		uint32_t area = (((osdb >> 11) & 0x7ff) + 1) * ((osdb & 0x7ff) + 1);

		if (!(wc & EXYNOS4412_FIMD_WINCON_ENWIN))
			continue;
		printk(KERN_INFO, "sc03e: fimd win%d wc=%08x osdb=%08x fb=%08x\n",
		       w, wc, osdb, add);
		/* Only adopt 32-bpp buffers that live outside the XNU window
		 * and fit in DRAM; anything else keeps the documented base. */
		if (((wc >> 2) & 0xf) < 0xb)
			continue;
		if (add < CONFIG_XNU_PHYS_BASE + CONFIG_XNU_MEMSIZE ||
		    add + EXYNOS4412_FB_BYTES > EXYNOS4412_DDRCELL_PA)
			continue;
		if (area > best_area) {
			best_area = area;
			fb_pa = add;
			sc03e_fimd_window = w;
			sc03e_fimd_wincon = wc;
		}
	}
out:
	sc03e_fb.address = (void *)fb_pa;
	printk(KERN_INFO, "sc03e: adopted scanout win%d @%08x\n",
	       sc03e_fimd_window, fb_pa);
}

int sc03e_init(void)
{
	volatile uint32_t *trace = (volatile uint32_t *)EXYNOS4412_PMU_INFORM6;
	volatile uint32_t *cell = (volatile uint32_t *)EXYNOS4412_DDRCELL_PA;
	uint32_t previous = trace[0], reason = trace[1];
	uint32_t ddr_valid = cell[0] == EXYNOS4412_DDRCELL_MAGIC && cell[1] <= 0xffffU;
	uint32_t ddr_stage = ddr_valid ? cell[1] : 0;
	uint32_t ddr_reason = ddr_valid ? cell[2] : 0;
	uint32_t pc = ddr_valid ? cell[3] : 0;

	/* S3C2410-style watchdog: the long LZ4 decode must not be reset. */
	writel(0, (void *)EXYNOS4412_WDT_BASE);

	memset(&i9100_previous_boot, 0, sizeof(i9100_previous_boot));
	i9100_previous_boot.magic = I9100_PREVIOUS_BOOT_MAGIC;
	i9100_previous_boot.version = 1;
	i9100_previous_boot.bytes = sizeof(i9100_previous_boot);
	i9100_previous_boot.valid =
		((previous & 0xffff0000U) == EXYNOS4412_STAGE_MAGIC ? 1U : 0U) |
		(ddr_valid ? 2U : 0U);
	i9100_previous_boot.inform6 = previous;
	i9100_previous_boot.inform7 = reason;
	i9100_previous_boot.stage = ddr_stage;
	i9100_previous_boot.reason = ddr_reason;
	i9100_previous_boot.pc = pc;
	if (ddr_valid) {
		i9100_previous_boot.lr = cell[4];
		i9100_previous_boot.far = cell[5];
		i9100_previous_boot.fsr = cell[6];
		if (cell[11] == 0x43505931U) {
			i9100_previous_boot.valid |= 4U;
			for (unsigned n = 0; n < 4; n++)
				i9100_previous_boot.reserved[n] = cell[7 + n];
		}
	}
	/* Consume the previous record before starting another attempt. */
	cell[0] = 0;
	trace[0] = 0x77660001U;
	trace[1] = 0;
	/* Clear sticky PMU INFORM2/3 (REBOOT_MODE_RECOVERY = 0x12345674) right
	 * after boot-source capture so any power-button reset or warm reboot
	 * returns straight to stock Android (BOOT), never looping in RECOVERY. */
	writel(0, (void *)EXYNOS4412_PMU_INFORM2);
	writel(0, (void *)EXYNOS4412_PMU_INFORM3);
	__asm__ __volatile__("dsb sy" ::: "memory");

	sc03e_adopt_scanout();

	/* Clear the adopted scanout to black (ARGB8888 opaque). */
	{
		volatile uint32_t *fb = (volatile uint32_t *)sc03e_fb.address;
		unsigned int i;

		for (i = 0; i < FB_WIDTH * FB_HEIGHT; i++)
			fb[i] = 0xFF000000;
	}

	printk(KERN_INFO, "sc03e: boot-source flags=%x inform2=%08x inform3=%08x\n",
	       i9100_boot_source.flags, i9100_boot_source.inform2,
	       i9100_boot_source.inform3);
	if ((previous & 0xffff0000U) == EXYNOS4412_STAGE_MAGIC)
		printk(KERN_INFO, "sc03e: previous stage=%08x reason=%08x pc=%08x\n",
		       previous, reason, pc);
	else if (ddr_valid)
		printk(KERN_INFO, "sc03e: previous DDR stage=%08x reason=%08x pc=%08x\n",
		       ddr_stage, ddr_reason, pc);
	return 0;
}

void uart_puts(const char *s)
{
	unsigned int base = i9100_is_real_hardware() ? EXYNOS4412_UART2_BASE
						      : EXYNOS4412_UART0_BASE;

	while (*s) {
		/* Bounded wait: an ungated/absent UART must never hang boot. */
		unsigned int t = 10000;

		while (!(readl((void *)(base + EXYNOS4412_UTRSTAT)) &
			 EXYNOS4412_UTRSTAT_TX_EMPTY)) {
			if (!--t)
				return;
		}
		writel((unsigned int)(*s++ & 0xff), (void *)(base + EXYNOS4412_UTXH));
	}
}

unsigned int i9100_hw_revision = 0xffffffffU;

static int sc03e_late_init(void)
{
	volatile uint32_t *p;
	unsigned int atag_addr;

	if (!i9100_is_real_hardware())
		return 0;
	p = (volatile uint32_t *)(boot_reg_r2 ? boot_reg_r2 : 0x40000100);
	atag_addr = (unsigned int)p;
	/* Bounded ATAG walk; malformed lengths stop the traversal. */
	if (atag_addr >= 0x40000000U && atag_addr < 0x40010000U && !(atag_addr & 3U)) {
		unsigned int end = atag_addr + 4096U;

		if (end > 0x40010000U)
			end = 0x40010000U;
		while ((unsigned int)p + 8U <= end) {
			unsigned int sz = p[0], tag = p[1];

			if (!sz || sz < 2 || sz > (end - (unsigned int)p) / 4U)
				break;
			if (tag == 0x54410007U && sz >= 3 && p[2] <= 15)
				i9100_hw_revision = p[2];
			p += sz;
		}
	}
	printk(KERN_INFO, "sc03e: hardware revision=%08x (ATAG)\n", i9100_hw_revision);
	printk(KERN_INFO, "battery: telemetry deferred to XNU (MAX17047)\n");
#if defined(CONFIG_EXYNOS_CDCACM4210)
	/* Bring up USB CDC AFTER simplefb is live so every diagnostic line is
	 * visible on the 720x1280 panel if USB enumeration fails. */
	usbcdc4210_init();
#endif
	return 0;
}

static const struct device sc03e_devices[] = {
	{ "simplefb", &sc03e_fb, "fb" },
};

struct board_data board_ops = {
	.name = "samsung-sc03e",
	.ops = {
		.early_init = sc03e_init,
		.late_init = sc03e_late_init,
	},
	.devices = sc03e_devices,
	.num_devices = ARRAY_SIZE(sc03e_devices),
	.quirks = 0
};
