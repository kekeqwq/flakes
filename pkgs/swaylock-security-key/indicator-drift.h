#ifndef INDICATOR_DRIFT_H
#define INDICATOR_DRIFT_H

#include <stdint.h>
#include <stdlib.h>

struct swaylock_state;

/* Start the once-per-second indicator drift timer. The offsets are applied
 * and clamped to the output by indicator_drift_clamp() during render. */
void indicator_drift_start(struct swaylock_state *state);

/* One random axis-aligned step (up/down/left/right) of the walk, with a
 * random magnitude in [min_step, max_step]. main() seeds srand() once at
 * startup; this is pure geometry aside from rand(). */
static inline void indicator_drift_step(int32_t *drift_x, int32_t *drift_y,
		int32_t min_step, int32_t max_step) {
	int32_t step = min_step + rand() % (max_step - min_step + 1);
	switch (rand() % 4) {
	case 0: *drift_y -= step; break; /* up */
	case 1: *drift_y += step; break; /* down */
	case 2: *drift_x -= step; break; /* left */
	default: *drift_x += step; break; /* right */
	}
}

/* Add the walk offset to the indicator's base position and clamp the result
 * so the whole indicator buffer (ring, clock, date, status) stays inside the
 * output. Positions are in the parent surface's coordinate space; the child
 * surface occupies buffer_width/scale by buffer_height/scale of it. Whenever
 * the clamp bites, the offset is rewritten to the nearest feasible value, so
 * the walk never has to "untravel" after touching an edge. */
static inline void indicator_drift_clamp(uint32_t out_width, uint32_t out_height,
		int32_t scale, int32_t *drift_x, int32_t *drift_y,
		int32_t base_x, int32_t base_y,
		int32_t buffer_width, int32_t buffer_height,
		int32_t *placed_x, int32_t *placed_y) {
	if (scale < 1) {
		scale = 1;
	}
	int32_t max_x = (int32_t)out_width - buffer_width / scale;
	int32_t max_y = (int32_t)out_height - buffer_height / scale;
	if (max_x < 0) {
		max_x = 0;
	}
	if (max_y < 0) {
		max_y = 0;
	}
	int32_t x = base_x + *drift_x;
	int32_t y = base_y + *drift_y;
	if (x < 0) {
		x = 0;
		*drift_x = -base_x;
	} else if (x > max_x) {
		x = max_x;
		*drift_x = max_x - base_x;
	}
	if (y < 0) {
		y = 0;
		*drift_y = -base_y;
	} else if (y > max_y) {
		y = max_y;
		*drift_y = max_y - base_y;
	}
	*placed_x = x;
	*placed_y = y;
}

#endif /* INDICATOR_DRIFT_H */