/* SYNTHETIC SAMPLE CODE. Analog front-end: redundant cell voltage sampling (TSR-01). */
#include "bms.h"

#define SAMPLE_PERIOD_MS 10u

extern bool hw_afe_convert(uint8_t channel, uint16_t mv_out[N_CELLS]);

static uint32_t last_sample_ms[2];

bool afe_read_cells(uint8_t channel, uint16_t mv_out[N_CELLS])
{
    if (channel > 1u) {
        return false;
    }
    if (!hw_afe_convert(channel, mv_out)) {
        fault_raise(FAULT_AFE_CHANNEL);
        return false;
    }
    last_sample_ms[channel] = time_ms();
    return true;
}

bool afe_channel_stale(uint8_t channel)
{
    return (time_ms() - last_sample_ms[channel]) > (2u * SAMPLE_PERIOD_MS);
}
