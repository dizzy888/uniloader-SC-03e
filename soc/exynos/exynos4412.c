/* SPDX-License-Identifier: GPL-2.0 */
/*
 * Exynos 4412 support for uniLoader (Samsung Galaxy S III alpha SC-03E).
 * S-Boot has already initialised clocks, DRAM, PMIC rails and the panel;
 * nothing SoC-wide needs re-programming before the board hook runs.
 */

#include <soc/exynos4412.h>

void soc_init(void) {

}
