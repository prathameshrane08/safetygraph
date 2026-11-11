/* SYNTHETIC SAMPLE CODE. Cell overvoltage detection (SWR-01). */
#include "bms.h"

#define CELL_MAX_MV        4250u
#define N_CONSECUTIVE      2u

static uint8_t over_count[N_CELLS];

void cell_monitor_step(void)
{
    uint16_t mv_a[N_CELLS];
    uint16_t mv_b[N_CELLS];
    bool ok_a = afe_read_cells(0u, mv_a);
    bool ok_b = afe_read_cells(1u, mv_b);

    for (uint16_t i = 0u; i < N_CELLS; i++) {
        /* Use the higher of the two channels: the safe side for overvoltage. */
        uint16_t mv = 0u;
        if (ok_a && mv_a[i] > mv) { mv = mv_a[i]; }
        if (ok_b && mv_b[i] > mv) { mv = mv_b[i]; }

        if (mv > CELL_MAX_MV) {
            if (over_count[i] < 255u) { over_count[i]++; }
        } else {
            over_count[i] = 0u;
        }
        if (over_count[i] >= N_CONSECUTIVE) {
            fault_raise(FAULT_OVERVOLT);
        }
    }
}
