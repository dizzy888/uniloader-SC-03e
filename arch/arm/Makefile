# SPDX-License-Identifier: GPL-2.0
#
# Copyright (c) 2025 Ivaylo Ivanov <ivo.ivanov.ivanov1@gmail.com>

obj-y += arm/start.o arm/load-kernel.o
ifeq ($(CONFIG_SAMSUNG_SC03E),y)
# SC-03E enters with CP10/11 disabled: integer-only bootstrap memcpy.
obj-y += arm/memcpy-sc03e.o
else
obj-y += arm/memcpy.o
endif
obj-y += arm/lz4dec.o
CFLAGS_lz4dec.o = -DLZPROG
