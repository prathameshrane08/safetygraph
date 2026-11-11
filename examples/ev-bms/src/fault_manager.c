/* SYNTHETIC SAMPLE CODE. Fault reaction (SWR-02): open contactors on critical faults. */
#include "bms.h"

static volatile fault_t latched = FAULT_NONE;

void fault_raise(fault_t fault)
{
    if (latched == FAULT_NONE) {
        latched = fault;
    }
    if (fault == FAULT_OVERVOLT || fault == FAULT_OVERTEMP) {
        /* Called from the 10 ms task: reaction well inside the 20 ms budget. */
        (void)contactor_request_open(REQ_FAULT_MANAGER, 0, 0u);
    }
}
