/* SYNTHETIC SAMPLE CODE. Downstream occlusion detection (SWR-03). */
#include "pump.h"
#define OCCLUSION_MMHG 600u
#define HOLD_MS        2000u
extern uint16_t downstream_pressure_mmhg(void);
static uint32_t above_since;
void occlusion_step(void)
{
    if (downstream_pressure_mmhg() > OCCLUSION_MMHG) {
        if (above_since == 0u) { above_since = time_ms(); }
        if (time_ms() - above_since >= HOLD_MS) {
            motor_stop();
            alarm_raise(ALARM_OCCLUSION, PRIO_HIGH);
        }
    } else {
        above_since = 0u;
    }
}
