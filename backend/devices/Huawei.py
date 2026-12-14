import logging

from .modbus_common import (
    HOLDING, FaultReg, ModbusInverter, ModbusRtuTransport, ModbusTcpTransport,
    Reg, parse_phases)


# =============================================================================
# Huawei SUN2000 inverters, optionally with a DTSU666-H / DDSU666-H power
# meter and a LUNA2000 battery.
#   single-phase: SUN2000-(2-6)KTL-L1
#   three-phase:  SUN2000-(3-10)KTL-M1, SUN2000-(12-25)K-MB0, MAP0 ...
#
# Battery: "has_battery" = auto (default: detected from the battery's rated
# capacity on the first reading), true or false.
# Grid meter: not read when device:system is off_grid or device:grid_meter
# is false. Grid import and export are then zero and the house load is the
# inverter's AC output.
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
    # Accumulated yield, kWh. Treated as PV energy; on hybrids it is not
    # confirmed whether Huawei counts battery discharge in it (verify on
    # hardware with a LUNA2000).
    'total_yield': Reg(32106, 'u32', 0.01, HOLDING),
    'meter_power': Reg(37113, 's32', 1.0, HOLDING),     # +export / -import, W
    'meter_export': Reg(37119, 's32', 0.01, HOLDING),   # Positive active energy, kWh
    'meter_import': Reg(37121, 's32', 0.01, HOLDING),   # Reverse active energy, kWh
    'meter_type': Reg(37125, 'u16', 1.0, HOLDING),      # 0 single-, 1 three-phase
}

# LUNA2000 battery (Huawei interface definitions, "energy storage" block)
BATTERY_REGISTERS = {
    'capacity': Reg(37758, 'u32', 1.0, HOLDING),         # Rated capacity, Wh
    'soc': Reg(37760, 'u16', 0.1, HOLDING),               # State of capacity, %
    'power': Reg(37765, 's32', 1.0, HOLDING),             # + charging / - discharging, W
    'total_charge': Reg(37780, 'u32', 0.01, HOLDING),     # Total charged, kWh
    'total_discharge': Reg(37782, 'u32', 0.01, HOLDING),  # Total discharged, kWh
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
        system = str(self.device_cfg.get('system', 'auto')).lower()
        self.has_meter = (system != 'off_grid'
                          and self.device_cfg.get('grid_meter', True) is not False)
        # The phase count comes from the meter type; without a meter it is
        # only known when configured.
        self._detect_phases = self.phases == 'auto' and self.has_meter
        battery = str(cfg.get('has_battery', 'auto')).lower()
        if battery not in ('auto', 'true', 'false'):
            raise ValueError(f"{self.NAME} device: invalid has_battery "
                             f"'{cfg.get('has_battery')}', expected auto, true or false")
        # None = detect on the first reading
        self.has_battery = None if battery == 'auto' else battery == 'true'

    def fault_registers(self):
        registers = dict(FAULT_REGISTERS)
        if self.has_battery:
            registers['battery_status'] = FaultReg('state', 37762)
        return registers

    def _detect_battery(self, transport):
        '''A LUNA2000 reports its rated capacity; no battery reads 0 or fails.'''
        try:
            capacity = BATTERY_REGISTERS['capacity'].read(transport)
        except Exception:
            capacity = 0
        self.has_battery = capacity > 0
        logging.info(f"{self.NAME} device: " + (
            f"battery detected ({capacity / 1000:g} kWh)" if self.has_battery
            else "no battery detected"))

    def read_values(self, transport):
        r = REGISTERS
        if self._detect_phases:
            self.phases = 3 if r['meter_type'].read(transport) == 1 else 1
            self._detect_phases = False
            logging.info(f"{self.NAME} device: detected {self.phases}-phase meter")
        if self.has_battery is None:
            self._detect_battery(transport)

        active_w = r['active_power'].read(transport)
        values = dict(
            total_produced_kwh=r['total_yield'].read(transport),
            pv_power_w=r['pv_power'].read(transport),
        )
        if self.has_meter:
            meter_w = r['meter_power'].read(transport)   # + = export
            values.update(
                total_fed_in_kwh=r['meter_export'].read(transport),
                total_imported_kwh=r['meter_import'].read(transport),
                grid_power_w=-meter_w,
                # Inverter AC output (incl. battery) minus what goes to the grid
                load_power_w=active_w - meter_w,
            )
        else:
            # Off-grid or no meter: nothing is bought or sold; the inverter's
            # AC output is what the house uses.
            values.update(
                total_fed_in_kwh=0.0,
                total_imported_kwh=0.0,
                grid_power_w=0.0,
                load_power_w=active_w,
            )
        if self.has_battery:
            b = BATTERY_REGISTERS
            values.update(
                battery_soc_percent=b['soc'].read(transport),
                battery_power_w=b['power'].read(transport),
                total_battery_charged_kwh=b['total_charge'].read(transport),
                total_battery_discharged_kwh=b['total_discharge'].read(transport),
            )
        return values
