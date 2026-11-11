/* SYNTHETIC SAMPLE CODE. Alarm escalation (SWR-05). */
#include "pump.h"
static uint32_t medium_since;
static bool acknowledged;
void alarm_ack(void) { acknowledged = true; }
void alarm_escalation_step(prio_t current)
{
    if (current == PRIO_MEDIUM && !acknowledged) {
        if (medium_since == 0u) { medium_since = time_ms(); }
        if (time_ms() - medium_since >= 120000u) {
            alarm_raise(ALARM_LOW_BATTERY, PRIO_HIGH);
        }
    } else {
        medium_since = 0u;
    }
}
