/* SYNTHETIC SAMPLE CODE. Air-in-line detection (SWR-06). */
#include "pump.h"
extern uint16_t ultrasonic_air_ul(void);
static uint32_t bubble_ul;
void air_in_line_step(void)
{
    uint16_t air = ultrasonic_air_ul();
    bubble_ul = air ? bubble_ul + air : 0u;
    if (bubble_ul > 50u) {
        motor_stop();
        alarm_raise(ALARM_AIR_IN_LINE, PRIO_HIGH);
    }
}
