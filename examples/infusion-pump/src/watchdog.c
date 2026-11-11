/* SYNTHETIC SAMPLE CODE. Watchdog on the supervisor task (SWR-02). */
#include "pump.h"
extern void hw_motor_power(bool on);
static uint32_t last_kick_ms;
void watchdog_kick(void) { last_kick_ms = time_ms(); }
void watchdog_check(void)
{
    if (time_ms() - last_kick_ms > 200u) {
        hw_motor_power(false);
    }
}
