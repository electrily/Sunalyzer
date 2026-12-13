from .modbus_common import (
    HOLDING, FaultReg, ModbusInverter, Reg, TRANSPORTS, parse_phases, read_sum)


# =============================================================================
# Sunsynk / Deye hybrid inverters (single-phase and three-phase).
# Also covers OEM rebrands of the same hardware (e.g. Sol-Ark).
#
# Transports ("connection"): solarman (WiFi/LAN logger, default),
# modbus_rtu (RS485) or modbus_tcp (RS485-to-Ethernet gateway).
#
# Models ("phases" / "variant"):
#   phases: 1             single-phase hybrids, e.g. Sunsynk 3.6-8kW,
#                         Deye SUN-xK-SG01LP1/SG03LP1/SG05LP1
#   phases: 3, variant lv three-phase low-voltage battery hybrids, e.g.
#                         Deye SUN-xK-SG04LP3/SG05LP3, Sunsynk 3-phase LV
#   phases: 3, variant hv three-phase high-voltage battery hybrids, e.g.
#                         Deye SUN-xK-SG01HP3/SG02HP3, Sunsynk 3-phase HV.
#                         Power registers are in units of 10 W.
#
# IMPORTANT - REGISTER MAP:
# Addresses and scales vary by model and firmware. The values below follow
# the de-facto-standard definitions used by the kellerza/sunsynk library and
# Solar Assistant. VERIFY THEM AGAINST YOUR OWN INVERTER (run with
# 'logging: verbose'). If a value reads wrong, adjust the map below or use
# the 'power_scale' setting. References:
#   - https://github.com/kellerza/sunsynk  (definitions/)
# =============================================================================

ENERGY_SCALE_KWH = 0.1


def _energy(address):
    '''32-bit lifetime energy counter, low word first, 0.1 kWh.'''
    return Reg(address, 'u32', ENERGY_SCALE_KWH, HOLDING, word_order='little')


def _power(address):
    '''Signed 16-bit power value in W (before power_scale).'''
    return Reg(address, 's16', 1.0, HOLDING)


# Each map: lifetime counters (kWh) and momentary powers (W).
# grid: positive = import, negative = export.
# battery_power: positive = discharging, negative = charging (Deye's sign).
REGISTER_MAPS = {
    'single_phase': {
        'total_pv': _energy(96),
        'total_export': _energy(81),
        'total_load': _energy(85),
        # Low word 78, high word 80 (79 is "today's import")
        'total_import': Reg(78, 'u32', ENERGY_SCALE_KWH, HOLDING,
                            word_order='little', high_address=80),
        'pv_power': [_power(186), _power(187)],
        'grid_power': _power(172),      # External CT clamp
        'load_power': _power(178),
        'battery_soc': Reg(184, 'u16', 1.0, HOLDING),
        'battery_power': _power(190),
        'total_battery_charge': _energy(72),
        'total_battery_discharge': _energy(74),
        'generator_power': _power(166),  # GEN port power
        # Raw fault data (kellerza/sunsynk single-phase map; unverified)
        'faults': {
            'run_state': FaultReg('state', 59),
            'warning_1': FaultReg('warning', 101),
            'warning_2': FaultReg('warning', 102),
            'fault_1': FaultReg('fault', 103),
            'fault_2': FaultReg('fault', 104),
            'fault_3': FaultReg('fault', 105),
            'fault_4': FaultReg('fault', 106),
        },
    },
    'three_phase': {
        'total_pv': _energy(534),
        'total_export': _energy(524),
        'total_load': _energy(527),
        'total_import': _energy(522),
        'pv_power': [_power(672), _power(673), _power(674), _power(675)],
        'grid_power': _power(625),      # Total grid power, all phases
        'load_power': _power(653),      # Total load power, all phases
        'battery_soc': Reg(588, 'u16', 1.0, HOLDING),
        'battery_power': _power(590),
        'total_battery_charge': _energy(516),
        'total_battery_discharge': _energy(518),
        'generator_power': _power(667),  # GEN port power, all phases
        # Raw fault data, from the Deye three-phase Modbus protocol:
        # 500 operating status (0 standby, 1 self-test, 2 normal, 3 alarm,
        # 4 fault), 553-554 warning words, 555-558 fault words (bits map to
        # the protocol's fault code table).
        'faults': {
            'run_state': FaultReg('state', 500),
            'warning_1': FaultReg('warning', 553),
            'warning_2': FaultReg('warning', 554),
            'fault_1': FaultReg('fault', 555),
            'fault_2': FaultReg('fault', 556),
            'fault_3': FaultReg('fault', 557),
            'fault_4': FaultReg('fault', 558),
        },
    },
}

# Default scale for the power registers per variant.
_VARIANT_POWER_SCALE = {'lv': 1.0, 'hv': 10.0}

# Kept as a module-level name so tests (and users) can register transports.
_TRANSPORTS = dict(TRANSPORTS)


class Sunsynk(ModbusInverter):
    NAME = 'Sunsynk'
    CONFIG_KEY = 'sunsynk'
    TRANSPORTS = _TRANSPORTS
    DEFAULT_CONNECTION = 'solarman'

    def configure(self, cfg):
        self.phases = parse_phases(cfg, self.NAME)
        variant = str(cfg.get('variant', 'lv')).lower()
        if variant not in _VARIANT_POWER_SCALE:
            raise ValueError(f"{self.NAME} device: invalid variant '{variant}', "
                             f"expected one of {sorted(_VARIANT_POWER_SCALE)}")
        if self.phases == 1:
            variant = 'lv'
        self.variant = variant
        self.power_scale = float(
            cfg.get('power_scale', _VARIANT_POWER_SCALE[variant]))
        self.registers = REGISTER_MAPS[
            'three_phase' if self.phases == 3 else 'single_phase']
        # All Sunsynk/Deye models here are hybrids; set has_battery: false
        # when no battery is connected (SoC/battery registers then read 0).
        self.has_battery = bool(cfg.get('has_battery', True))
        # Generator on the inverter's GEN port (device: generator: true)
        self.has_generator = bool(self.device_cfg.get('generator', False))

    def fault_registers(self):
        return self.registers['faults']

    def read_values(self, transport):
        m = self.registers
        s = self.power_scale
        values = dict(
            total_produced_kwh=m['total_pv'].read(transport),
            total_fed_in_kwh=m['total_export'].read(transport),
            total_consumed_kwh=m['total_load'].read(transport),
            total_imported_kwh=m['total_import'].read(transport),
            pv_power_w=read_sum(transport, m['pv_power']) * s,
            grid_power_w=m['grid_power'].read(transport) * s,
            load_power_w=m['load_power'].read(transport) * s,
        )
        if self.has_battery:
            values.update(
                battery_soc_percent=m['battery_soc'].read(transport),
                # Deye: + discharging; Sunalyzer: + charging
                battery_power_w=-m['battery_power'].read(transport) * s,
                total_battery_charged_kwh=m['total_battery_charge'].read(transport),
                total_battery_discharged_kwh=m['total_battery_discharge'].read(transport),
            )
        if self.has_generator:
            values['generator_power_w'] = m['generator_power'].read(transport) * s
        return values
