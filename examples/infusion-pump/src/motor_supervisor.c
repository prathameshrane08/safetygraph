/* SYNTHETIC SAMPLE CODE. Independent motor speed supervision (SWR-01). */
#include "pump.h"
extern uint32_t encoder_rate_ul_h(void);
extern uint32_t commanded_rate_ul_h(void);
static uint8_t deviations;
void supervisor_100ms(void)
{
    uint32_t cmd = commanded_rate_ul_h();
    uint32_t act = encoder_rate_ul_h();
    uint32_t diff = (act > cmd) ? act - cmd : cmd - act;
    deviations = (diff * 100u > cmd * 5u) ? (uint8_t)(deviations + 1u) : 0u;
    if (deviations >= 2u) {
        motor_stop();
        alarm_raise(ALARM_MOTOR, PRIO_HIGH);
    }
}
