import asyncio
import logging

from .modbus_common import apply_readings, init_data, parse_has_battery, parse_phases


# =============================================================================
# GoodWe inverters, single-phase and three-phase, read locally through the
# WiFi/LAN communication module using the 'goodwe' library
# (https://github.com/marcelblijleven/goodwe).
#
#   ET/EH/BT/BH   three-phase hybrids (GW5K-ET ... GW10K-ET, GW-BT)
#   ES/EM/BP      single-phase hybrids (GW5048D-ES, GW3648-EM ...)
#   EH single-phase is handled by the ET family in the library.
#   DT/MS/D-NS/XS grid-tie (D-NS/XS/MS single-phase, DT/SDT three-phase)
#
# Dongles:
#   - WiFi Kit / LAN Kit / WiFi/LAN Kit-20: UDP port 8899 (default).
#   - Newer modules (2023+ "WiFi/LAN Kit-20" firmware, Ezlink3000) also
#     answer Modbus TCP on port 502: set "port: 502" if UDP gets no reply.
#
# The family is auto-detected unless "family" is set. "phases" is
# informational: the library reads the right registers per family.
# Grid power from the library is +export / -import.
# =============================================================================


def _first(data, *keys):
    '''Returns the first non-None value among the given keys.'''
    for key in keys:
        value = data.get(key)
        if value is not None:
            return value
    return None


# Raw fault data from the goodwe runtime values: name -> (kind, key).
FAULT_KEYS = {
    'work_mode': ('state', 'work_mode'),
    'error_codes': ('fault', 'error_codes'),
    'warning_code': ('warning', 'warning_code'),
    'diagnose_result': ('warning', 'diagnose_result'),
}


def map_fault_words(data, has_battery=False):
    '''Raw fault/warning/status words from goodwe runtime data, or None.
    With a battery, the inverter's battery status is included.'''
    keys = dict(FAULT_KEYS)
    if has_battery:
        keys['battery_status'] = ('state', 'battery_status')
    words = {name: {'kind': kind, 'value': int(data[key])}
             for name, (kind, key) in keys.items()
             if isinstance(data.get(key), (int, float))}
    return words or None


def has_battery_data(data):
    '''True if the inverter reports a battery: it gives a state of charge and
    its battery mode is not 0 ("no battery").'''
    if data.get('battery_soc') is None:
        return False
    return data.get('battery_mode', 1) != 0


def map_battery_data(data):
    '''apply_readings() battery values from goodwe runtime data. Battery
    power is reported + discharging; Sunalyzer uses + charging. Lifetime
    totals are only reported by some families (ET); else left out.'''
    values = dict(battery_soc_percent=float(data['battery_soc']),
                  battery_power_w=-float(data.get('pbattery1') or 0))
    charged = data.get('e_bat_charge_total')
    discharged = data.get('e_bat_discharge_total')
    if charged is not None and discharged is not None:
        values.update(total_battery_charged_kwh=float(charged),
                      total_battery_discharged_kwh=float(discharged))
    return values


def map_runtime_data(data, has_meter=True):
    '''Maps a goodwe runtime data dict onto apply_readings() kwargs.
    has_meter False (off-grid / no meter): no grid values are used.'''
    produced = _first(data, 'e_total')
    if produced is None:
        raise ValueError("inverter did not report total PV energy")
    values = dict(
        total_produced_kwh=float(produced),
        pv_power_w=float(_first(data, 'ppv') or 0),
        load_power_w=_first(data, 'house_consumption', 'load_ptotal'),
    )
    if not has_meter:
        values.update(total_fed_in_kwh=0.0, total_imported_kwh=0.0,
                      grid_power_w=0.0)
        load_total = _first(data, 'e_load_total')
        if load_total is not None:
            values['total_consumed_kwh'] = float(load_total)
        return values
    grid_export_w = _first(data, 'active_power', 'meter_active_power',
                           'pgrid') or 0
    fed_in = _first(data, 'meter_e_total_exp', 'e_total_exp')
    imported = _first(data, 'meter_e_total_imp', 'e_total_imp')
    if fed_in is None:
        raise ValueError("inverter did not report export energy")
    values.update(total_fed_in_kwh=float(fed_in),
                  grid_power_w=-float(grid_export_w))
    load_total = _first(data, 'e_load_total')
    if load_total is not None:
        values['total_consumed_kwh'] = float(load_total)
    elif imported is not None:
        values['total_imported_kwh'] = float(imported)
    else:
        raise ValueError("inverter did not report load or import energy")
    return values


class GoodWe:
    NAME = 'GoodWe'

    def __init__(self, config):
        cfg = config.config_data['goodwe']
        self.host_name = cfg['host_name']
        self.port = int(cfg.get('port', 8899))
        self.family = cfg.get('family')
        self.comm_addr = int(cfg.get('comm_addr', 0))
        self.phases = parse_phases(cfg, self.NAME)
        device_cfg = config.config_data.get('device') or {}
        system = str(device_cfg.get('system', 'auto')).lower()
        self.has_meter = (system != 'off_grid'
                          and device_cfg.get('grid_meter', True) is not False)
        self.has_battery = parse_has_battery(cfg, self.NAME)   # None = auto
        init_data(self)

        logging.info(f"{self.NAME} device: using {self.host_name}:{self.port}")
        try:
            self.update()
        except Exception:
            logging.error(
                f"{self.NAME} device: Error: connecting to the device failed")
            raise

    async def _read(self):
        import goodwe
        # Connect on every update: the goodwe transports are bound to the
        # event loop they were created in, and asyncio.run() makes a new one.
        # Once detected, the family is reused so discovery runs only once.
        inverter = await goodwe.connect(
            self.host_name, port=self.port, family=self.family,
            comm_addr=self.comm_addr, timeout=2, retries=3)
        if self.family is None:
            self.family = type(inverter).__name__
            logging.info(f"{self.NAME} device: found {inverter.model_name} "
                         f"(family {self.family}, "
                         f"serial {inverter.serial_number})")
        return await inverter.read_runtime_data()

    def update(self):
        '''Updates all device stats.'''
        try:
            data = asyncio.run(self._read())
            if self.has_battery is None:
                self.has_battery = has_battery_data(data)
                logging.info(f"{self.NAME} device: " + (
                    "battery detected" if self.has_battery else "no battery detected"))
            values = map_runtime_data(data, self.has_meter)
            if self.has_battery and data.get('battery_soc') is not None:
                values.update(map_battery_data(data))
            apply_readings(self, self.NAME, **values)
            self.fault_words = map_fault_words(data, self.has_battery)
        except Exception as e:
            logging.error(f"{self.NAME} device: error communicating with "
                          f"{self.host_name}:{self.port}: {e}")
            raise
