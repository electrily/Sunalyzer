from .modbus_common import INPUT, FaultReg, ModbusInverter, Reg, parse_phases


# =============================================================================
# Solis (Ginlong) hybrid inverters, single-phase and three-phase.
#   e.g. RHI-(3-6)K-48ES-5G, S6-EH1P (single-phase),
#        RHI-3P(5-10)K-HVES-5G, S6-EH3P (three-phase)
#
# Transports ("connection"):
#   - modbus_rtu : RS485 port (COM / meter-free RS485), 9600 8N1, unit 1.
#   - solarman   : Solarman-made Solis loggers (e.g. "DLS-W", LSW-3 based)
#                  that answer the Solarman V5 protocol on port 8899.
#   - modbus_tcp : RS485-to-Ethernet/WiFi gateway on the inverter's RS485.
#   Note: the Solis S3-WIFI-ST cloud stick (2023+) does not offer a local
#   Modbus interface - use RS485 or a gateway alongside it.
#
# Single- and three-phase hybrids share the same summary registers below,
# so "phases" is informational for Solis.
#
# REGISTER MAP (input registers / FC4, 32-bit values high word first),
# from the Solis hybrid RS485 Modbus protocol. VERIFY ON YOUR INVERTER.
# =============================================================================

REGISTERS = {
    'total_pv': Reg(33029, 'u32', 1.0, INPUT),        # Total PV energy, kWh
    'pv_power': Reg(33057, 'u32', 1.0, INPUT),        # Total DC power, W
    'meter_power': Reg(33130, 's32', 1.0, INPUT),     # Meter total active power, W
    'load_power': Reg(33147, 'u16', 1.0, INPUT),      # House load power, W
    'total_import': Reg(33169, 'u32', 1.0, INPUT),    # Total grid import, kWh
    'total_export': Reg(33173, 'u32', 1.0, INPUT),    # Total grid export, kWh
    'total_load': Reg(33177, 'u32', 1.0, INPUT),      # Total load energy, kWh
}

# Raw fault data (Solis hybrid RS485 protocol, unverified): inverter status
# 33095, fault status words 01-05 at 33116-33120, working status 33121.
FAULT_REGISTERS = {
    'inverter_status': FaultReg('state', 33095, table=INPUT),
    'fault_1_grid': FaultReg('fault', 33116, table=INPUT),
    'fault_2_backup': FaultReg('fault', 33117, table=INPUT),
    'fault_3_battery': FaultReg('fault', 33118, table=INPUT),
    'fault_4_inverter': FaultReg('fault', 33119, table=INPUT),
    'fault_5_inverter': FaultReg('fault', 33120, table=INPUT),
    'working_status': FaultReg('state', 33121, table=INPUT),
}


class Solis(ModbusInverter):
    NAME = 'Solis'
    CONFIG_KEY = 'solis'
    DEFAULT_CONNECTION = 'modbus_rtu'
    FAULT_REGISTERS = FAULT_REGISTERS

    def configure(self, cfg):
        self.phases = parse_phases(cfg, self.NAME)
        # Solis meters report export as positive. Set to True if your
        # installation reports the opposite sign.
        self.invert_grid_power = bool(cfg.get('invert_grid_power', False))

    def read_values(self, transport):
        r = REGISTERS
        meter_w = r['meter_power'].read(transport)
        grid_w = meter_w if self.invert_grid_power else -meter_w
        return dict(
            total_produced_kwh=r['total_pv'].read(transport),
            total_fed_in_kwh=r['total_export'].read(transport),
            total_consumed_kwh=r['total_load'].read(transport),
            pv_power_w=r['pv_power'].read(transport),
            grid_power_w=grid_w,
            load_power_w=r['load_power'].read(transport),
        )
