/* SPDX-License-Identifier: GPL-2.0+ */
/*
 * G7615 V1 / G7615A board LED abstraction.
 *
 * G7615 V1 drives WPS (GPIO 38) and LAN1 2.5G (GPIO 37) directly, active-low.
 * G7615A drives those LEDs through a 16-bit 74HC595 shift register whose
 * outputs are also active-low (bit 3 = WPS, bit 10 = LAN1 2.5G).
 */
#ifndef __G7615_LED_H__
#define __G7615_LED_H__

#include <stdbool.h>

#define G7615_LED_74HC595_STATE_MASK	0x7fffU

static inline unsigned short g7615_led_74hc595_apply(unsigned short state,
						     unsigned short mask,
						     bool on)
{
	/* Active-low output: on clears the bit, off sets it; bit 15 unused. */
	if (on)
		state &= (unsigned short)~mask;
	else
		state |= mask;
	return state & G7615_LED_74HC595_STATE_MASK;
}

void g7615_led_init(void);

void g7615_led_set_wps(bool on);
bool g7615_led_wps_is_on(void);

void g7615_led_set_lan1(bool on);
bool g7615_led_lan1_is_on(void);
void g7615_led_lan1_dir_init(void);

unsigned short g7615_led_74hc595_state(void);

#endif /* __G7615_LED_H__ */
