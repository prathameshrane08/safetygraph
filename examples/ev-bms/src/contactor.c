/* SYNTHETIC SAMPLE CODE. Contactor control (SWR-02, TSR-05, SWR-06). */
#include "bms.h"

extern bool hw_contactor_drive(bool closed);
extern bool hw_aux_contact_closed(void);
extern bool vcu_mac_valid(const uint8_t *mac, uint32_t counter);

static uint32_t last_counter;

void contactor_open_now(void)
{
    (void)hw_contactor_drive(false);
}

bool contactor_request_open(requester_t who, const uint8_t *mac, uint32_t counter)
{
    if (who == REQ_VCU) {
        if (counter <= last_counter || !vcu_mac_valid(mac, counter)) {
            return false;
        }
        last_counter = counter;
    }
    contactor_open_now();
    return true;
}

void contactor_weld_check(uint32_t open_cmd_ms)
{
    if ((time_ms() - open_cmd_ms) > 100u && hw_aux_contact_closed()) {
        fault_raise(FAULT_CONTACTOR_WELD);
    }
}
