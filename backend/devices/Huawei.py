import logging

from .modbus_common import (
    HOLDING, FaultReg, ModbusInverter, ModbusRtuTransport, ModbusTcpTransport,
    Reg, parse_phases)


# =============================================================================
# Huawei SUN2000 inverters with a DTSU666-H / DDSU666-H power meter.
#   single-phase: SUN2000-(2-6)KTL-L1
#   three-phase:  SUN2000-(3-10)KTL-M1, SUN2000-(12-25)K-MB0, MAP0 ...
#
# Transports ("connection"):
#   - modbus_tcp (default): Smart Dongle (SDongleA-05 / SDongleB-06) on
#     port 502, unit 1. Enable "Modbus TCP" (unrestricted) for the dongle in
#     the FusionSolar app (Settings > Communication configuration).
#     Alternatively the inverter's built-in WLAN hotspot: host 192.168.200.1,
#     port 6607, unit 0.
#   - modbus_rtu: RS485 on the COM port, 9600 8N1.
#
# "phases" may be 1, 3 or "auto" (default): auto reads the meter type.
#
# REGISTER MAP (holding registers / FC3, 32-bit values high word first),
# from the Huawei "SUN2000 MODBUS Interface Definitions".
# =============================================================================

REGISTERS = {
    'pv_power': Reg(32064, 's32', 1.0, HOLDING),        # Input (DC) power, W
    'active_power': Reg(32080, 's32', 1.0, HOLDING),    # AC active power, W
    'total_yield': Reg(32106, 'u32', 0.01, HOLDING),    # Accumulated yield, kWh
    'meter_power': Reg(37113, 's32', 1.0, HOLDING),     # +export / -import, W
    'meter_export': Reg(37119, 's32', 0.01, HOLDING),   # Positive active energy, kWh
    'meter_import': Reg(37121, 's32', 0.01, HOLDING),   # Reverse active energy, kWh
    'meter_type': Reg(37125, 'u16', 1.0, HOLDING),      # 0 single-, 1 three-phase
}

# Raw fault data: alarm bitfields 32008-32010, device status 32089 and fault
# code 32090 (Huawei SUN2000 Modbus interface definitions; bit meanings to be
# confirmed per model).
FAULT_REGISTERS = {
    'device_status': FaultReg('state', 32089),
    'fault_code': FaultReg('fault', 32090),
    'alarm_1': FaultReg('fault', 32008),
    'alarm_2': FaultReg('fault', 32009),
    'alarm_3': FaultReg('fault', 32010),
}


def _tcp(cfg):
    return ModbusTcpTransport(
        dict({'connect_delay_s': 1.0}, **cfg), default_port=502)


_TRANSPORTS = {
    'modbus_tcp': _tcp,
    'modbus_rtu': ModbusRtuTransport,
}


class Huawei(ModbusInverter):
    NAME = 'Huawei'
    CONFIG_KEY = 'huawei'
    TRANSPORTS = _TRANSPORTS
    DEFAULT_CONNECTION = 'modbus_tcp'
    FAULT_REGISTERS = FAULT_REGISTERS

    def configure(self, cfg):
        self.phases = parse_phases(cfg, self.NAME, allow_auto=True)
        self._detect_phases = self.phases == 'auto'

    def read_values(self, transport):
        r = REGISTERS
        if self._detect_phases:
            self.phases = 3 if r['meter_type'].read(transport) == 1 else 1
            self._detect_phases = False
            logging.info(f"{self.NAME} device: detected {self.phases}-phase meter")

        active_w = r['active_power'].read(transport)
        meter_w = r['meter_power'].read(transport)   # + = export
        return dict(
            total_produced_kwh=r['total_yield'].read(transport),
            total_fed_in_kwh=r['meter_export'].read(transport),
            total_imported_kwh=r['meter_import'].read(transport),
            pv_power_w=r['pv_power'].read(transport),
            grid_power_w=-meter_w,
            # Inverter AC output (incl. battery) minus what goes to the grid
            load_power_w=active_w - meter_w,
        )
