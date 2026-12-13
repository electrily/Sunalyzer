from .modbus_common import INPUT, FaultReg, ModbusInverter, Reg, parse_phases


# =============================================================================
# Sungrow hybrid inverters, single-phase and three-phase.
#   single-phase: SH3.0-6.0RS, SH8.0/10RS
#   three-phase:  SH5.0-10RT(-V112/-20), SH15-25T
#
# Transports ("connection"):
#   - modbus_tcp (default): WiNet-S / WiNet-S2 dongle or the inverter's LAN
#     port, port 502, unit 1. WiNet-S firmware from 2023 onwards serves
#     Modbus TCP directly; update the dongle if it refuses connections.
#   - modbus_rtu: RS485 (COM2), 9600 8N1.
#
# Single- and three-phase hybrids share the summary registers below, so
# "phases" is informational for Sungrow.
#
# REGISTER MAP (input registers / FC4, 32-bit values LOW word first).
# Sungrow documents 1-based addresses; the wire address is doc - 1 and the
# values below are already wire addresses. From the Sungrow "Communication
# Protocol for Residential Hybrid Inverter". VERIFY ON YOUR INVERTER.
# =============================================================================


def _u32(doc_address, scale):
    return Reg(doc_address - 1, 'u32', scale, INPUT, word_order='little')


def _s32(doc_address, scale=1.0):
    return Reg(doc_address - 1, 's32', scale, INPUT, word_order='little')


REGISTERS = {
    'pv_power': _u32(5017, 1.0),          # Total DC power, W
    'load_power': _s32(13008),            # Load power, W
    'export_power': _s32(13010),          # +export / -import, W
    'total_pv': _u32(13003, 0.1),         # Total PV generation, kWh
    'total_import': _u32(13037, 0.1),     # Total import energy, kWh
    'total_export': _u32(13046, 0.1),     # Total export energy, kWh
}

# Raw fault data (doc addresses 5038 work state, 5045 fault/alarm code; the
# fault code is only meaningful in fault or alarm state). Documented for SG
# string inverters; to be confirmed on SH hybrids.
FAULT_REGISTERS = {
    'work_state': FaultReg('state', 5038 - 1, table=INPUT),
    'fault_code': FaultReg('fault', 5045 - 1, table=INPUT),
}


class Sungrow(ModbusInverter):
    NAME = 'Sungrow'
    CONFIG_KEY = 'sungrow'
    DEFAULT_CONNECTION = 'modbus_tcp'
    FAULT_REGISTERS = FAULT_REGISTERS

    def configure(self, cfg):
        self.phases = parse_phases(cfg, self.NAME)

    def read_values(self, transport):
        r = REGISTERS
        return dict(
            total_produced_kwh=r['total_pv'].read(transport),
            total_fed_in_kwh=r['total_export'].read(transport),
            total_imported_kwh=r['total_import'].read(transport),
            pv_power_w=r['pv_power'].read(transport),
            grid_power_w=-r['export_power'].read(transport),
            load_power_w=r['load_power'].read(transport),
        )
