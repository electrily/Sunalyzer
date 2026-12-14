from .modbus_common import (
    INPUT, FaultReg, ModbusInverter, ModbusRtuTransport, ModbusTcpTransport,
    Reg, parse_phases)


# =============================================================================
# Growatt storage/hybrid inverters, single-phase and three-phase.
#   single-phase: SPH 3000-6000, SPA 3000-6000
#   three-phase:  SPH 4000-10000TL3 BH(-UP), SPA 4000-10000TL3 BH
#
# Transports ("connection"):
#   - modbus_rtu (default): the inverter's RS485 port (often labelled
#     "RS485" or "SYS COM"), 9600 8N1, unit 1.
#   - modbus_tcp: an RS485-to-Ethernet/WiFi gateway on that port.
#   Note: the ShineWiFi-X / ShineLAN-X sticks (incl. 2023+ revisions) only
#   talk to the Growatt cloud and offer no local interface. Keep the stick
#   if you want the app, and add an RS485 adapter or gateway for Sunalyzer.
#
# Single- and three-phase models share the summary registers below, so
# "phases" is informational for Growatt.
#
# REGISTER MAP (input registers / FC4, 32-bit values high word first,
# 0.1 W / 0.1 kWh), from the "Growatt Inverter Modbus RTU Protocol" v1.24
# (storage section 1000-1124). VERIFY ON YOUR INVERTER.
# =============================================================================


def _u32(address):
    return Reg(address, 'u32', 0.1, INPUT)


REGISTERS = {
    'pv_power': _u32(1),             # Ppv, W
    'total_pv': _u32(91),            # Epv_total, kWh
    'import_power': _u32(1021),      # PactouserTotal (grid -> house), W
    'export_power': _u32(1029),      # PactogridTotal (house -> grid), W
    'load_power': _u32(1037),        # PLocalLoad total, W
    'total_import': _u32(1046),      # Etouser_total, kWh
    'total_export': _u32(1050),      # Etogrid_total, kWh
}

# Battery data as the inverter reports it (storage section 1000-1124,
# 0.1 W / 0.1 kWh, unverified per model).
BATTERY_REGISTERS = {
    'discharge_power': _u32(1009),   # Pdischarge, W
    'charge_power': _u32(1011),      # Pcharge, W
    'soc': Reg(1014, 'u16', 1.0, INPUT),  # %
    'total_discharge': _u32(1054),   # Edischarge_total, kWh
    'total_charge': _u32(1058),      # Echarge_total, kWh
}

# Raw fault data: inverter status (input 0) and fault code (input 105).
# Some models (e.g. SPH-TL3) report faults in input 1001-1008 instead, so
# these are to be confirmed per model.
FAULT_REGISTERS = {
    'inverter_status': FaultReg('state', 0, table=INPUT),
    'fault_code': FaultReg('fault', 105, table=INPUT),
}

_TRANSPORTS = {
    'modbus_rtu': ModbusRtuTransport,
    'modbus_tcp': ModbusTcpTransport,
}


class Growatt(ModbusInverter):
    NAME = 'Growatt'
    CONFIG_KEY = 'growatt'
    TRANSPORTS = _TRANSPORTS
    DEFAULT_CONNECTION = 'modbus_rtu'
    FAULT_REGISTERS = FAULT_REGISTERS
    BATTERY_REGISTERS = BATTERY_REGISTERS

    def configure(self, cfg):
        self.phases = parse_phases(cfg, self.NAME)

    def battery_power_w(self, transport):
        return (BATTERY_REGISTERS['charge_power'].read(transport)
                - BATTERY_REGISTERS['discharge_power'].read(transport))

    def read_values(self, transport):
        r = REGISTERS
        values = dict(
            total_produced_kwh=r['total_pv'].read(transport),
            pv_power_w=r['pv_power'].read(transport),
        )
        load_w = r['load_power'].read(transport)
        if not self.has_meter:
            values.update(self.no_grid_values(load_w))
            return values
        values.update(
            total_fed_in_kwh=r['total_export'].read(transport),
            total_imported_kwh=r['total_import'].read(transport),
            grid_power_w=(r['import_power'].read(transport)
                          - r['export_power'].read(transport)),
            load_power_w=load_w,
        )
        return values
