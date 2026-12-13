#ifndef LOCK_STATUS_H
#define LOCK_STATUS_H

#include <cairo.h>

/* Draw the lock vector and battery/power status below the date. The layout
 * is driven by the clock font size, not the ring radius, so the text keeps a
 * fixed size independently of the indicator ring. The drawn bounding box is
 * reported relative to the ring center (half_width, top, bottom) so the
 * caller can fit the ring snugly around it. */
void draw_lock_status(cairo_t *cr, double center, double date_baseline,
		double ring_center, double font, double *half_width,
		double *top, double *bottom);

#endif
