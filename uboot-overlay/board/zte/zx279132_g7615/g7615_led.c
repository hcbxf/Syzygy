// SPDX-License-Identifier: GPL-2.0+
/*
 * Board LED driver for ZTE G7615 V1 / G7615A (ZX279132).
 *
 * G7615 V1:
 *   WPS LED    = GPIO 38 (bank2.6, active-low)
 *   LAN1 2.5G  = GPIO 37 (bank2.5, active-low)
 *
 * G7615A (CONFIG_TARGET_ZTE_G7615A):
 *   Both LEDs live behind a 16-bit 74HC595 shift register (active-low):
 *     bit 3  = WPS green LED
 *     bit 10 = LAN1 2.5G link/activity LED
 *     data  = GPIO 49, clock = GPIO 47, latch = GPIO 50,
 *     aux   = GPIO 55, output-enable = GPIO 65
 *   State starts at 0x7fff (all LEDs off), is masked to 15 bits and shifted
 *   out LSB-first with the verified 1 ms bit-bang timing.
 */

#include <asm/io.h>
#include <linux/bitops.h>
#include <linux/delay.h>
#include <linux/types.h>
#include <g7615_led.h>

#include "syzygy_board_config.h"

#define G7615_GPIO_BASE			SYZYGY_GPIO_BASE
#define G7615_GPIO_BANK_STRIDE		0x40UL
#define G7615_GPIO_DIR			0x00
#define G7615_GPIO_DATA			0x14
#define G7615_GPIO_SET			0x18
#define G7615_GPIO_CLEAR		0x1c

static inline void __iomem *led_gpio_bank(unsigned int gpio)
{
	return (void __iomem *)(G7615_GPIO_BASE +
				(unsigned long)(gpio >> 4) * G7615_GPIO_BANK_STRIDE);
}

#if SYZYGY_LED_74HC595

static void led_gpio_dir_out(unsigned int gpio, int high)
{
	void __iomem *bank = led_gpio_bank(gpio);
	u16 mask = BIT(gpio & 0xf);
	u16 dir;

	writew(mask, bank + (high ? G7615_GPIO_SET : G7615_GPIO_CLEAR));
	dir = readw(bank + G7615_GPIO_DIR);
	writew(dir | mask, bank + G7615_GPIO_DIR);
}

static unsigned short g_led_74hc595_state = SYZYGY_74HC595_INIT_STATE;

static void led_74hc595_shift(unsigned short state)
{
	unsigned int bit;

	/*
	 * Verified G7615A bit-bang sequence:
	 *   OE=1, latch=0, aux=1
	 *   16x: data=LSB, delay 1ms, clock=0, delay 1ms, clock=1, delay 1ms
	 *   latch=1, aux=0
	 */
	led_gpio_dir_out(SYZYGY_74HC595_GPIO_OE, 1);
	led_gpio_dir_out(SYZYGY_74HC595_GPIO_LATCH, 0);
	led_gpio_dir_out(SYZYGY_74HC595_GPIO_AUX, 1);

	for (bit = 0; bit < 16; bit++) {
		led_gpio_dir_out(SYZYGY_74HC595_GPIO_DATA,
				 (state >> bit) & 1U);
		mdelay(1);
		led_gpio_dir_out(SYZYGY_74HC595_GPIO_CLK, 0);
		mdelay(1);
		led_gpio_dir_out(SYZYGY_74HC595_GPIO_CLK, 1);
		mdelay(1);
	}

	led_gpio_dir_out(SYZYGY_74HC595_GPIO_LATCH, 1);
	led_gpio_dir_out(SYZYGY_74HC595_GPIO_AUX, 0);
}

static void led_74hc595_set_mask(unsigned short mask, bool on)
{
	g_led_74hc595_state = g7615_led_74hc595_apply(g_led_74hc595_state,
						       mask, on);
	led_74hc595_shift(g_led_74hc595_state);
}

void g7615_led_init(void)
{
	g_led_74hc595_state = SYZYGY_74HC595_INIT_STATE;
	led_74hc595_shift(g_led_74hc595_state);
}

void g7615_led_set_wps(bool on)
{
	led_74hc595_set_mask(BIT(SYZYGY_LED_WPS_74HC595_BIT), on);
}

bool g7615_led_wps_is_on(void)
{
	return !(g_led_74hc595_state & BIT(SYZYGY_LED_WPS_74HC595_BIT));
}

void g7615_led_set_lan1(bool on)
{
	led_74hc595_set_mask(BIT(SYZYGY_LED_LAN1_74HC595_BIT), on);
}

bool g7615_led_lan1_is_on(void)
{
	return !(g_led_74hc595_state & BIT(SYZYGY_LED_LAN1_74HC595_BIT));
}

void g7615_led_lan1_dir_init(void)
{
	/* All outputs are already shifted off by g7615_led_init(). */
}

unsigned short g7615_led_74hc595_state(void)
{
	return g_led_74hc595_state;
}

#else /* direct GPIO LEDs (G7615 V1 / HX5-FM1Pro / G301-XG) */

static int led_gpio_get(unsigned int gpio)
{
	u16 v = readw(led_gpio_bank(gpio) + G7615_GPIO_DATA);

	return !!(v & BIT(gpio & 0xf));
}

static void led_gpio_set_active_low(unsigned int gpio, bool on)
{
	void __iomem *bank = led_gpio_bank(gpio);
	u16 mask = BIT(gpio & 0xf);
	u16 dir;

	/* Active-low: on -> CLEAR (+0x1c), off -> SET (+0x18) */
	writew(mask, bank + (on ? G7615_GPIO_CLEAR : G7615_GPIO_SET));
	dir = readw(bank + G7615_GPIO_DIR);
	writew(dir | mask, bank + G7615_GPIO_DIR);
}

void g7615_led_init(void)
{
}

void g7615_led_set_wps(bool on)
{
	led_gpio_set_active_low(SYZYGY_GPIO_LED_WPS, on);
}

bool g7615_led_wps_is_on(void)
{
	return !led_gpio_get(SYZYGY_GPIO_LED_WPS);
}

void g7615_led_set_lan1(bool on)
{
	void __iomem *bank = led_gpio_bank(SYZYGY_GPIO_LED_LAN1_2G5);
	u16 mask = BIT(SYZYGY_GPIO_LED_LAN1_2G5 & 0xf);

	/* Keep atomic SET/CLEAR writes so sibling Bank 2 GPIOs are untouched */
	writew(mask, bank + (on ? G7615_GPIO_CLEAR : G7615_GPIO_SET));
}

bool g7615_led_lan1_is_on(void)
{
	return !led_gpio_get(SYZYGY_GPIO_LED_LAN1_2G5);
}

void g7615_led_lan1_dir_init(void)
{
	void __iomem *bank = led_gpio_bank(SYZYGY_GPIO_LED_LAN1_2G5);
	u16 mask = BIT(SYZYGY_GPIO_LED_LAN1_2G5 & 0xf);
	u16 dir = readw(bank + G7615_GPIO_DIR);

	if (!(dir & mask)) {
		g7615_led_set_lan1(false);
		writew(dir | mask, bank + G7615_GPIO_DIR);
	}
}

unsigned short g7615_led_74hc595_state(void)
{
	return 0;
}

#endif /* SYZYGY_LED_74HC595 */
