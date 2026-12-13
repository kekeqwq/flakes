#include <stdbool.h>
#include <stdint.h>

#include "indicator-drift.h"
#include "loop.h"
#include "swaylock.h"

/* Once per second the walk picks a new axis-aligned direction. The offsets
 * are applied and clamped by indicator_drift_clamp() in render_frame(), which
 * bounds the walk by the output geometry; the timer re-arms itself like the
 * wallpaper slide module does. There is nothing to clean up on unlock: the
 * event loop and every timer die with the process. */
#define INDICATOR_DRIFT_INTERVAL_MS 1000
#define INDICATOR_DRIFT_MIN_STEP 10
#define INDICATOR_DRIFT_MAX_STEP 36

static void indicator_drift_tick(void *data) {
	struct swaylock_state *state = data;
	loop_add_timer(state->eventloop, INDICATOR_DRIFT_INTERVAL_MS,
			indicator_drift_tick, state);

	struct swaylock_surface *surface;
	bool moved = false;
	wl_list_for_each(surface, &state->surfaces, link) {
		if (surface->width == 0 || surface->height == 0) {
			continue;
		}
		indicator_drift_step(&surface->drift_x, &surface->drift_y,
				INDICATOR_DRIFT_MIN_STEP, INDICATOR_DRIFT_MAX_STEP);
		moved = true;
	}
	if (moved) {
		damage_state(state);
	}
}

void indicator_drift_start(struct swaylock_state *state) {
	loop_add_timer(state->eventloop, INDICATOR_DRIFT_INTERVAL_MS,
			indicator_drift_tick, state);
}