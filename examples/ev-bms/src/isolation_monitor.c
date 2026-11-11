/* SYNTHETIC SAMPLE CODE. Isolation resistance monitoring (SWR-04). */
#include "bms.h"

#define MIN_OHM_PER_V 500u

extern uint32_t hw_isolation_ohm(void);
extern uint16_t pack_voltage_v(void);

void isolation_step_1s(void)
{
    uint32_t r = hw_isolation_ohm();
    uint32_t limit = (uint32_t)MIN_OHM_PER_V * pack_voltage_v();
    if (r < limit) {
        fault_raise(FAULT_ISOLATION);
    }
}
