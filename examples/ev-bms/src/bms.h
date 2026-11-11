/* SYNTHETIC SAMPLE CODE for the SafetyGraph demo project. Not production firmware. */
#ifndef BMS_H
#define BMS_H

#include <stdbool.h>
#include <stdint.h>

#define N_CELLS 96u

typedef enum { FAULT_NONE = 0, FAULT_OVERVOLT, FAULT_OVERTEMP, FAULT_ISOLATION, FAULT_AFE_CHANNEL, FAULT_CONTACTOR_WELD } fault_t;

void fault_raise(fault_t fault);
uint32_t time_ms(void);

/* afe_driver.c */
bool afe_read_cells(uint8_t channel, uint16_t mv_out[N_CELLS]);

/* contactor.c */
typedef enum { REQ_FAULT_MANAGER, REQ_VCU } requester_t;
bool contactor_request_open(requester_t who, const uint8_t *mac, uint32_t counter);
void contactor_open_now(void);

/* thermal_monitor.c */
uint16_t thermal_current_limit_a(int16_t max_cell_temp_c10, uint16_t nominal_a);

#endif
