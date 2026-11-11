/* SYNTHETIC SAMPLE CODE for the SafetyGraph demo project. Not medical device software. */
#ifndef PUMP_H
#define PUMP_H
#include <stdbool.h>
#include <stdint.h>
typedef enum { ALARM_NONE, ALARM_MOTOR, ALARM_OCCLUSION, ALARM_LOW_BATTERY, ALARM_AIR_IN_LINE } alarm_t;
typedef enum { PRIO_LOW, PRIO_MEDIUM, PRIO_HIGH } prio_t;
void alarm_raise(alarm_t a, prio_t p);
void motor_stop(void);
uint32_t time_ms(void);
#endif
