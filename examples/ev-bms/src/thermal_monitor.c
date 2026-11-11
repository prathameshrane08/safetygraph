/* SYNTHETIC SAMPLE CODE. Thermal derating and trip (SWR-03). Temperatures in 0.1 C. */
#include "bms.h"

#define DERATE_START_C10 600
#define TRIP_C10         650

uint16_t thermal_current_limit_a(int16_t max_cell_temp_c10, uint16_t nominal_a)
{
    if (max_cell_temp_c10 >= TRIP_C10) {
        fault_raise(FAULT_OVERTEMP);
        return 0u;
    }
    if (max_cell_temp_c10 > DERATE_START_C10) {
        /* Linear derate from 100 % at 60 C to 0 % at 65 C. */
        int32_t span = TRIP_C10 - DERATE_START_C10;
        int32_t left = TRIP_C10 - max_cell_temp_c10;
        return (uint16_t)(((int32_t)nominal_a * left) / span);
    }
    return nominal_a;
}
