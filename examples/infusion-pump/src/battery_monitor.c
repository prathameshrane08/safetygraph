/* SYNTHETIC SAMPLE CODE. Remaining runtime estimate and low-battery alarm (SWR-04). */
#include "pump.h"
extern uint16_t battery_mah_left(void);
extern uint16_t load_ma(void);
void battery_step_1s(void)
{
    uint32_t minutes = (uint32_t)battery_mah_left() * 60u / (load_ma() ? load_ma() : 1u);
    if (minutes <= 5u) {
        alarm_raise(ALARM_LOW_BATTERY, PRIO_HIGH);
    } else if (minutes <= 30u) {
        alarm_raise(ALARM_LOW_BATTERY, PRIO_MEDIUM);
    }
}
