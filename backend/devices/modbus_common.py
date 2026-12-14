import logging
import time


# =============================================================================
# Shared building blocks for Modbus based inverter drivers.
#
# Transports (selected per device via the "connection" config field):
#
#   - solarman   : WiFi/LAN data logger ("dongle") speaking the Solarman V5
#                  protocol on TCP port 8899. Used by Deye, Sunsynk, Sol-Ark,
#                  many Solis and some other OEM dongles (LSW-3, LSE-3 ...).
#                  Requires 'pysolarmanv5'.
#   - modbus_tcp : plain Modbus TCP. Used by Huawei SDongleA / inverter WLAN,
#                  Sungrow WiNet-S / LAN port, and any RS485-to-Ethernet/WiFi
#                  gateway (e.g. Elfin EW11, Waveshare). Requires 'pymodbus'.
#   - modbus_rtu : USB-RS485 adapter wired to the inverter's RS485/BMS-free
#                  meter port. Requires 'pymodbus' and the serial device being
#                  passed into the container.
#
# Everything is read locally - no cloud, in keeping with Sunalyzer's design.
# =============================================================================


HOLDING = 'holding'   # Modbus function code 3
INPUT = 'input'       # Modbus function code 4


class SolarmanTransport:
    '''Reads registers via the Solarman V5 protocol (WiFi/LAN data logger).'''

    def __init__(self, cfg):
        self.host_name = cfg['host_name']
        self.logger_serial = int(cfg['logger_serial'])
        self.port = int(cfg.get('port', 8899))
        self.mb_slave_id = int(cfg.get('mb_slave_id', 1))
        # Some newer (2023+) logger firmwares occasionally send duplicated or
        # trailing frames; pysolarmanv5's error correction copes with that.
        self.error_correction = bool(cfg.get('error_correction', True))
        self._client = None

    def describe(self):
        return (f"Solarman V5 {self.host_name}:{self.port} "
                f"(logger serial {self.logger_serial})")

    def open(self):
        # Imported lazily so the module loads without pysolarmanv5 installed.
        from pysolarmanv5 import PySolarmanV5
        self._client = PySolarmanV5(
            self.host_name,
            self.logger_serial,
            port=self.port,
            mb_slave_id=self.mb_slave_id,
            socket_timeout=5,
            v5_error_correction=self.error_correction,
            verbose=False)

    def read_holding_registers(self, address, count):
        return self._client.read_holding_registers(address, count)

    def read_input_registers(self, address, count):
        return self._client.read_input_registers(address, count)

    def close(self):
        if self._client is not None:
            try:
                self._client.disconnect()
            except Exception:
                pass
            self._client = None


class _PymodbusTransport:
    '''Common read logic for the pymodbus based transports.'''

    mb_slave_id = 1
    _client = None

    def _check(self, result, address):
        if result.isError():
            raise IOError(f"Modbus error reading register {address}: {result}")
        return result.registers

    def read_holding_registers(self, address, count):
        return self._check(self._client.read_holding_registers(
            address, count=count, slave=self.mb_slave_id), address)

    def read_input_registers(self, address, count):
        return self._check(self._client.read_input_registers(
            address, count=count, slave=self.mb_slave_id), address)

    def close(self):
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass
            self._client = None


class ModbusRtuTransport(_PymodbusTransport):
    '''Reads registers via Modbus RTU over a serial line (USB-RS485 adapter).'''

    def __init__(self, cfg):
        self.serial_port = cfg['serial_port']
        self.baudrate = int(cfg.get('baudrate', 9600))
        self.parity = str(cfg.get('parity', 'N'))
        self.stopbits = int(cfg.get('stopbits', 1))
        self.bytesize = int(cfg.get('bytesize', 8))
        self.mb_slave_id = int(cfg.get('mb_slave_id', 1))
        self._client = None

    def describe(self):
        return (f"Modbus RTU {self.serial_port}@{self.baudrate} "
                f"{self.bytesize}{self.parity}{self.stopbits} "
                f"(slave {self.mb_slave_id})")

    def open(self):
        from pymodbus.client import ModbusSerialClient
        self._client = ModbusSerialClient(
            port=self.serial_port,
            baudrate=self.baudrate,
            parity=self.parity,
            stopbits=self.stopbits,
            bytesize=self.bytesize,
            timeout=5)
        if not self._client.connect():
            raise ConnectionError(
                f"could not open serial port {self.serial_port}")


class ModbusTcpTransport(_PymodbusTransport):
    '''Reads registers via Modbus TCP (dongle, LAN port or RS485 gateway).'''

    def __init__(self, cfg, default_port=502):
        self.host_name = cfg['host_name']
        self.port = int(cfg.get('port', default_port))
        self.mb_slave_id = int(cfg.get('mb_slave_id', 1))
        # Huawei SDongle and some gateways reject requests sent immediately
        # after the TCP handshake, so allow a short settle time.
        self.connect_delay_s = float(cfg.get('connect_delay_s', 0))
        self._client = None

    def describe(self):
        return (f"Modbus TCP {self.host_name}:{self.port} "
                f"(unit {self.mb_slave_id})")

    def open(self):
        from pymodbus.client import ModbusTcpClient
        self._client = ModbusTcpClient(
            self.host_name, port=self.port, timeout=5)
        if not self._client.connect():
            raise ConnectionError(
                f"could not connect to {self.host_name}:{self.port}")
        if self.connect_delay_s > 0:
            time.sleep(self.connect_delay_s)


TRANSPORTS = {
    'solarman': SolarmanTransport,
    'modbus_rtu': ModbusRtuTransport,
    'modbus_tcp': ModbusTcpTransport,
}


def make_transport(cfg, transports, default, device_name):
    '''Builds the transport selected by cfg['connection'].'''
    connection = str(cfg.get('connection', default)).lower()
    if connection not in transports:
        raise ValueError(
            f"{device_name} device: unknown connection '{connection}', "
            f"expected one of {sorted(transports)}")
    return transports[connection](cfg)


def parse_phases(cfg, device_name, allow_auto=False):
    '''Validates the "phases" setting: 1, 3 or (where supported) "auto".'''
    value = cfg.get('phases', 'auto' if allow_auto else 1)
    if allow_auto and str(value).lower() == 'auto':
        return 'auto'
    try:
        phases = int(value)
    except (TypeError, ValueError):
        phases = None
    if phases not in (1, 3):
        allowed = "1, 3 or auto" if allow_auto else "1 or 3"
        raise ValueError(
            f"{device_name} device: invalid phases '{value}', expected {allowed}")
    return phases


# -----------------------------------------------------------------------------
# Register decoding
# -----------------------------------------------------------------------------

class Reg:
    '''Describes one value in the inverter's register map.

    address    : first register address (as sent on the wire)
    kind       : 'u16', 's16', 'u32', 's32'
    scale      : multiplier applied to the raw integer
    table      : HOLDING (FC3) or INPUT (FC4)
    word_order : for 32-bit values, 'big' (high word first) or 'little'
    '''

    def __init__(self, address, kind='u16', scale=1.0, table=HOLDING,
                 word_order='big', high_address=None):
        self.address = address
        self.kind = kind
        self.scale = scale
        self.table = table
        self.word_order = word_order
        # For 32-bit values whose words are not adjacent (e.g. Deye
        # single-phase grid import: low word 78, high word 80).
        self.high_address = high_address

    @property
    def count(self):
        return 2 if self.kind in ('u32', 's32') else 1

    def decode(self, words):
        if self.count == 1:
            raw = words[0]
            if self.kind == 's16' and raw >= 0x8000:
                raw -= 0x10000
        else:
            hi, lo = (words[0], words[1]) if self.word_order == 'big' \
                else (words[1], words[0])
            raw = (hi << 16) | lo
            if self.kind == 's32' and raw >= 0x80000000:
                raw -= 0x100000000
        return raw * self.scale

    def read(self, transport):
        read = (transport.read_input_registers if self.table == INPUT
                else transport.read_holding_registers)
        if self.high_address is not None:
            low = read(self.address, 1)[0]
            high = read(self.high_address, 1)[0]
            words = [high, low] if self.word_order == 'big' else [low, high]
        else:
            words = read(self.address, self.count)
        return self.decode(words)


# -----------------------------------------------------------------------------
# Raw fault, warning and status words
# -----------------------------------------------------------------------------

# What a fault word holds. Decoding the values into vendor codes and fixes is
# a separate step (see doc/fault_detection_design.md, layer 1).
FAULT_KINDS = ('state', 'warning', 'fault')


class FaultReg(Reg):
    '''A register holding a running state, warning bits/code or fault
    bits/code. kind is one of FAULT_KINDS.'''

    def __init__(self, kind, address, kind_of_value='u16', table=HOLDING,
                 word_order='big'):
        if kind not in FAULT_KINDS:
            raise ValueError(f"unknown fault register kind '{kind}'")
        super().__init__(address, kind_of_value, 1, table, word_order)
        self.fault_kind = kind


def read_fault_words(transport, registers, device_name):
    '''Reads raw fault words: {name: {'kind': ..., 'value': int}}.

    Each word is read on its own and a failing read only skips that word, so
    a wrong or unsupported fault register never breaks power monitoring.
    Returns None when no word could be read.'''
    words = {}
    for name, reg in registers.items():
        try:
            words[name] = {'kind': reg.fault_kind,
                           'value': int(reg.read(transport))}
        except Exception as e:
            logging.debug(f"{device_name} device: could not read fault "
                          f"word '{name}' (register {reg.address}): {e}")
    return words or None


def read_sum(transport, regs):
    '''Reads and sums a list of registers (e.g. PV1 + PV2 + ...).'''
    return sum(r.read(transport) for r in regs)


# -----------------------------------------------------------------------------
# Mapping onto Sunalyzer's data model
# -----------------------------------------------------------------------------

DATA_FIELDS = (
    'total_energy_produced_kwh',
    'total_energy_consumed_kwh',
    'total_energy_fed_in_kwh',
    'current_power_produced_kw',
    'current_power_consumed_from_grid_kw',
    'current_power_consumed_from_pv_kw',
    'current_power_consumed_total_kw',
    'current_power_fed_in_kw',
)


# Optional values: None when the device does not report them.
#   battery_soc_percent                  state of charge, %
#   current_power_battery_kw             + charging / - discharging
#   total_energy_battery_charged_kwh     lifetime energy into the battery
#   total_energy_battery_discharged_kwh  lifetime energy out of the battery
#   total_energy_imported_kwh            lifetime energy bought from the grid
#   current_power_generator_kw           power supplied by a generator
#   fault_words                          raw fault/alarm/status words, see
#                                        read_fault_words() (decoded later)
OPTIONAL_FIELDS = (
    'battery_soc_percent',
    'current_power_battery_kw',
    'total_energy_battery_charged_kwh',
    'total_energy_battery_discharged_kwh',
    'total_energy_imported_kwh',
    'current_power_generator_kw',
    'fault_words',
)


def init_data(device):
    '''Initialises the values Sunalyzer reads from a device.'''
    for name in DATA_FIELDS:
        setattr(device, name, 0.0)
    for name in OPTIONAL_FIELDS:
        setattr(device, name, None)
    if not hasattr(device, 'has_battery'):
        device.has_battery = False


def apply_readings(device, name, *,
                   total_produced_kwh,
                   total_fed_in_kwh,
                   pv_power_w,
                   grid_power_w,
                   total_consumed_kwh=None,
                   total_imported_kwh=None,
                   load_power_w=None,
                   battery_power_w=None,
                   battery_soc_percent=None,
                   total_battery_charged_kwh=None,
                   total_battery_discharged_kwh=None,
                   generator_power_w=None):
    '''Maps raw readings onto Sunalyzer's data model.

    grid_power_w is signed: positive = importing from the grid,
    negative = feeding into the grid. If the inverter reports house load
    directly (hybrids with a battery), pass load_power_w; otherwise it is
    derived from PV and grid power. Likewise total_consumed_kwh is derived
    from imported + produced - fed in (- battery charged + discharged, when
    the battery counters are given) when not reported directly.

    Battery values are optional. battery_power_w is signed:
    positive = charging, negative = discharging.
    '''
    device.total_energy_imported_kwh = total_imported_kwh
    device.battery_soc_percent = battery_soc_percent
    device.current_power_battery_kw = (
        None if battery_power_w is None else battery_power_w * 0.001)
    device.total_energy_battery_charged_kwh = total_battery_charged_kwh
    device.total_energy_battery_discharged_kwh = total_battery_discharged_kwh
    device.current_power_generator_kw = (
        None if generator_power_w is None else max(generator_power_w, 0.0) * 0.001)

    if total_consumed_kwh is None:
        if total_imported_kwh is None:
            raise ValueError("need total_consumed_kwh or total_imported_kwh")
        # Energy balance: what the house used = produced + bought - sold,
        # minus what went into the battery and plus what came back out.
        battery_net_kwh = 0.0
        if (total_battery_charged_kwh is not None
                and total_battery_discharged_kwh is not None):
            battery_net_kwh = total_battery_charged_kwh - total_battery_discharged_kwh
        total_consumed_kwh = max(
            total_imported_kwh + total_produced_kwh - total_fed_in_kwh
            - battery_net_kwh, 0.0)

    production_kw = max(pv_power_w * 0.001, 0.0)
    grid_kw = grid_power_w * 0.001
    fed_in_kw = -grid_kw if grid_kw < 0.0 else 0.0
    from_grid_kw = grid_kw if grid_kw > 0.0 else 0.0
    if load_power_w is None:
        total_kw = max(production_kw + grid_kw, 0.0)
    else:
        total_kw = max(load_power_w * 0.001, 0.0)
    from_pv_kw = max(total_kw - from_grid_kw, 0.0)

    if logging.getLogger().level == logging.DEBUG:
        logging.debug(f"{name} device: values:\n"
                      f" - Total produced: {total_produced_kwh} kWh\n"
                      f" - Total consumption: {total_consumed_kwh} kWh\n"
                      f" - Total fed in: {total_fed_in_kwh} kWh\n"
                      f" - Current production: {production_kw} kW\n"
                      f" - Current feed-in: {fed_in_kw} kW\n"
                      f" - Current consumption from grid: {from_grid_kw} kW\n"
                      f" - Current consumption from PV: {from_pv_kw} kW\n"
                      f" - Current total consumption: {total_kw} kW\n"
                      f" - Battery: {battery_soc_percent} %, "
                      f"{battery_power_w} W (+ charging), "
                      f"charged {total_battery_charged_kwh} kWh, "
                      f"discharged {total_battery_discharged_kwh} kWh\n"
                      f" - Total imported: {total_imported_kwh} kWh")

    device.total_energy_produced_kwh = total_produced_kwh
    device.total_energy_consumed_kwh = total_consumed_kwh
    device.total_energy_fed_in_kwh = total_fed_in_kwh
    device.current_power_produced_kw = production_kw
    device.current_power_fed_in_kw = fed_in_kw
    device.current_power_consumed_from_grid_kw = from_grid_kw
    device.current_power_consumed_from_pv_kw = from_pv_kw
    device.current_power_consumed_total_kw = total_kw


def parse_has_battery(cfg, device_name):
    '''The "has_battery" setting: True, False or None (= "auto", detect).'''
    value = cfg.get('has_battery', 'auto')
    if isinstance(value, bool):
        return value
    value = str(value).lower()
    if value not in ('auto', 'true', 'false'):
        raise ValueError(f"{device_name} device: invalid has_battery '{value}', "
                         f"expected auto, true or false")
    return None if value == 'auto' else value == 'true'


class ModbusInverter:
    '''Base class: open transport, read the map, apply readings, close.

    Subclasses set NAME, TRANSPORTS, DEFAULT_CONNECTION, and implement
    read_values(transport) returning the kwargs for apply_readings().

    Generic grid and battery handling, for every inverter brand:

    * Grid: self.has_meter is False off-grid (device:system off_grid) or
      without a grid meter (device:grid_meter false). read_values() then
      skips the grid registers and returns no_grid_values().
    * Battery: subclasses describe the battery data their inverter reports
      in BATTERY_REGISTERS ('soc' %, 'power' W with + = charging,
      'total_charge' / 'total_discharge' kWh); battery_power_w() can be
      overridden where the inverter reports a magnitude plus a direction.
      "has_battery" (auto | true | false) per device; auto checks on the
      first reading whether the inverter reports battery data (non-zero
      state of charge or lifetime charge/discharge).
      BATTERY_FAULT_REGISTERS are added to the raw fault data when a
      battery is present. A failing battery read is logged and skipped;
      it never stops the PV and grid data.
    '''

    NAME = 'Modbus'
    CONFIG_KEY = None
    TRANSPORTS = TRANSPORTS
    DEFAULT_CONNECTION = 'modbus_tcp'
    BATTERY_REGISTERS = None
    BATTERY_FAULT_REGISTERS = None

    def __init__(self, config):
        self.cfg = config.config_data[self.CONFIG_KEY]
        # General settings (device:system, device:generator, ...)
        self.device_cfg = config.config_data.get('device') or {}
        self.system = str(self.device_cfg.get('system', 'auto')).lower()
        self.grid_connected = self.system != 'off_grid'
        self.has_meter = (self.grid_connected
                          and self.device_cfg.get('grid_meter', True) is not False)
        self.has_battery = (parse_has_battery(self.cfg, self.NAME)
                            if self.BATTERY_REGISTERS else False)
        self.configure(self.cfg)
        self.transport = make_transport(
            self.cfg, self.TRANSPORTS, self.DEFAULT_CONNECTION, self.NAME)
        logging.info(f"{self.NAME} device: using {self.transport.describe()}")
        init_data(self)

        # Test connection by doing an initial update
        try:
            self.update()
        except Exception:
            logging.error(
                f"{self.NAME} device: Error: connecting to the device failed")
            raise

    def configure(self, cfg):
        '''Hook for subclasses to parse device specific settings.'''

    def read_values(self, transport):
        raise NotImplementedError

    @staticmethod
    def no_grid_values(load_power_w):
        '''apply_readings() grid values when there is no grid or no meter:
        nothing bought or sold.'''
        return dict(total_fed_in_kwh=0.0, total_imported_kwh=0.0,
                    grid_power_w=0.0, load_power_w=load_power_w)

    # --- Battery ------------------------------------------------------------

    def detect_battery(self, transport):
        '''True if the inverter reports a battery: its battery registers can
        be read and show something (a state of charge above 0, or energy
        charged or discharged). Registers that read 0 mean no battery; a new
        battery that has never been used can be forced with has_battery: true.'''
        b = self.BATTERY_REGISTERS
        try:
            if b['soc'].read(transport) > 0:
                return True
            return (b['total_charge'].read(transport) > 0
                    or b['total_discharge'].read(transport) > 0)
        except Exception:
            return False

    def battery_power_w(self, transport):
        '''Battery power in W, + charging / - discharging.'''
        return self.BATTERY_REGISTERS['power'].read(transport)

    def read_battery(self, transport):
        '''apply_readings() battery values; {} when they cannot be read.'''
        b = self.BATTERY_REGISTERS
        try:
            return dict(
                battery_soc_percent=b['soc'].read(transport),
                battery_power_w=self.battery_power_w(transport),
                total_battery_charged_kwh=b['total_charge'].read(transport),
                total_battery_discharged_kwh=b['total_discharge'].read(transport),
            )
        except Exception as e:
            logging.warning(f"{self.NAME} device: could not read battery data: {e}")
            return {}

    def fault_registers(self):
        '''{name: FaultReg} to read each update, or None (no fault data).'''
        registers = dict(getattr(self, 'FAULT_REGISTERS', None) or {})
        if self.has_battery and self.BATTERY_FAULT_REGISTERS:
            registers.update(self.BATTERY_FAULT_REGISTERS)
        return registers or None

    def update(self):
        '''Updates all device stats.'''
        try:
            self.transport.open()
            if self.has_battery is None:
                self.has_battery = self.detect_battery(self.transport)
                logging.info(f"{self.NAME} device: " + (
                    "battery detected" if self.has_battery else "no battery detected"))
            values = self.read_values(self.transport)
            if self.has_battery and self.BATTERY_REGISTERS:
                values.update(self.read_battery(self.transport))
            apply_readings(self, self.NAME, **values)
            registers = self.fault_registers()
            if registers:
                self.fault_words = read_fault_words(
                    self.transport, registers, self.NAME)
        except Exception as e:
            logging.error(f"{self.NAME} device: error communicating with "
                          f"{self.transport.describe()}: {e}")
            raise
        finally:
            self.transport.close()
