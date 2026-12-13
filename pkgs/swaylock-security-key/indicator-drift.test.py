"""Exercise the indicator drift walk and its on-screen clamp: the ring and its
text move every second yet can never leave the output, and a clamped walk stays
feasible so it never sticks to an edge."""
from pathlib import Path
import subprocess
import sys
import tempfile

header, compiler = sys.argv[1:]
driver = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include "HEADER"

static int32_t max_offset(uint32_t out, int32_t buffer, int32_t scale) {
	int32_t max = (int32_t)out - buffer / scale;
	return max < 0 ? 0 : max;
}

int main(void) {
	// A centered indicator without drift stays exactly at its base position.
	int32_t dx = 0, dy = 0, px, py;
	indicator_drift_clamp(1440, 960, 2, &dx, &dy, 476, 236, 976, 976, &px, &py);
	assert(px == 476 && py == 236 && dx == 0 && dy == 0);

	// Drift beyond the right/bottom edge clamps to the bound and rewrites the
	// offset to the nearest feasible value; re-placing is then stable.
	dx = 100000; dy = 100000;
	indicator_drift_clamp(1440, 960, 2, &dx, &dy, 476, 236, 976, 976, &px, &py);
	assert(px == 952 && py == 472);
	assert(dx == 952 - 476 && dy == 472 - 236);
	int32_t sx = dx, sy = dy, tx, ty;
	indicator_drift_clamp(1440, 960, 2, &sx, &sy, 476, 236, 976, 976, &tx, &ty);
	assert(tx == px && ty == py && sx == dx && sy == dy);

	// Drift beyond the left/top edge clamps to zero.
	dx = -100000; dy = -100000;
	indicator_drift_clamp(1440, 960, 2, &dx, &dy, 476, 236, 976, 976, &px, &py);
	assert(px == 0 && py == 0 && dx == -476 && dy == -236);

	// An indicator larger than the output pins to the top-left corner.
	dx = 50; dy = -50;
	indicator_drift_clamp(800, 600, 1, &dx, &dy, 100, 100, 2000, 2000, &px, &py);
	assert(px == 0 && py == 0);

	// A degenerate scale cannot divide by zero.
	dx = 0; dy = 0;
	indicator_drift_clamp(1440, 960, 0, &dx, &dy, 200, 150, 400, 400, &px, &py);
	assert(px == 200 && py == 150);

	// Randomized fuzz: the placed position always stays inside the output and
	// the rewritten offset is always feasible for the next frame.
	srand(20261214);
	for (int i = 0; i < 20000; i++) {
		uint32_t ow = 320 + rand() % 5000;
		uint32_t oh = 240 + rand() % 4000;
		int32_t scale = 1 + rand() % 3;
		int32_t bw = rand() % (int32_t)ow + 200;
		int32_t bh = rand() % (int32_t)oh + 200;
		int32_t bx = (int32_t)(ow / 2) - bw / (2 * scale) + 2 / scale;
		int32_t by = (int32_t)(oh / 2) - (bw / 2 + 4);
		int32_t ox = (int32_t)(rand() % 200001) - 100000;
		int32_t oy = (int32_t)(rand() % 200001) - 100000;
		int32_t rx, ry;
		indicator_drift_clamp(ow, oh, scale, &ox, &oy, bx, by, bw, bh, &rx, &ry);
		assert(rx >= 0 && rx <= max_offset(ow, bw, scale));
		assert(ry >= 0 && ry <= max_offset(oh, bh, scale));
		int32_t sx2 = ox, sy2 = oy, tx2, ty2;
		indicator_drift_clamp(ow, oh, scale, &sx2, &sy2, bx, by, bw, bh, &tx2, &ty2);
		assert(tx2 == rx && ty2 == ry && sx2 == ox && sy2 == oy);
	}

	// The walk steps exactly one axis at a time by a bounded random amount and
	// eventually exercises both axes.
	srand(42);
	int32_t wx = 0, wy = 0;
	bool saw_x = false, saw_y = false;
	for (int i = 0; i < 4000; i++) {
		int32_t bx = wx, by = wy;
		indicator_drift_step(&wx, &wy, 10, 36);
		int32_t adx = wx - bx, ady = wy - by;
		assert((adx == 0) != (ady == 0));
		int32_t magnitude = adx != 0 ? (adx < 0 ? -adx : adx) : (ady < 0 ? -ady : ady);
		assert(magnitude >= 10 && magnitude <= 36);
		if (adx != 0) saw_x = true; else saw_y = true;
	}
	assert(saw_x && saw_y);

	puts("indicator-drift: bounds clamp, edge rewrite, idempotence, fuzz and bounded walk PASS");
	return 0;
}
'''
with tempfile.TemporaryDirectory() as directory:
    work = Path(directory)
    main = work / "test.c"
    main.write_text(driver.replace('"HEADER"', f'"{Path(header).resolve()}"'))
    binary = work / "indicator-drift-test"
    subprocess.run([compiler, "-std=c11", "-Wall", "-Wextra", "-Werror",
                    str(main), "-o", str(binary)], check=True)
    subprocess.run([str(binary)], check=True)