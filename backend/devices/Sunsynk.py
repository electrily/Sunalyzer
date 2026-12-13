from .modbus_common import (
    HOLDING, ModbusInverter, Reg, TRANSPORTS, parse_phases, read_sum)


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
REGISTER_MAPS = {
    'single_phase': {
        'total_pv': _energy(96),
        'total_export': _energy(81),
        'total_load': _energy(85),
        'pv_power': [_power(186), _power(187)],
        'grid_power': _power(172),      # External CT clamp
        'load_power': _power(178),
    },
    'three_phase': {
        'total_pv': _energy(534),
        'total_export': _energy(524),
        'total_load': _energy(527),
        'pv_power': [_power(672), _power(673), _power(674), _power(675)],
        'grid_power': _power(625),      # Total grid power, all phases
        'load_power': _power(653),      # Total load power, all phases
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

    def read_values(self, transport):
        m = self.registers
        s = self.power_scale
        return dict(
            total_produced_kwh=m['total_pv'].read(transport),
            total_fed_in_kwh=m['total_export'].read(transport),
            total_consumed_kwh=m['total_load'].read(transport),
            pv_power_w=read_sum(transport, m['pv_power']) * s,
            grid_power_w=m['grid_power'].read(transport) * s,
            load_power_w=m['load_power'].read(transport) * s,
        )
