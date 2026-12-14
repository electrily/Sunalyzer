'''Battery and off-grid support for every inverter brand: the battery data
and errors come from what each inverter reports.'''
import pytest

from devices.Solis import Solis
from devices.Sungrow import Sungrow
from devices.Growatt import Growatt
from devices.GoodWe import has_battery_data, map_battery_data, map_runtime_data, map_fault_words
from devices.Fronius import map_battery_flow


class FakeConfig:
    def __init__(self, key, cfg, device=None):
        self.config_data = {key: cfg, 'device': device or {}}


class FakeTransport:
    def __init__(self, regs, missing=()):
        self.regs = regs
        self.missing = set(missing)
        self.reads = []

    def describe(self):
        return "fake"

    def open(self):
        pass

    def close(self):
        pass

    def read_input_registers(self, address, count):
        self.reads.append(address)
        if address in self.missing:
            raise IOError(f"illegal data address {address}")
        return [self.regs.get(address + i, 0) for i in range(count)]

    read_holding_registers = read_input_registers


def big(address, value):
    value &= 0xFFFFFFFF
    return {address: value >> 16, address + 1: value & 0xFFFF}


def little(address, value):
    value &= 0xFFFFFFFF
    return {address: value & 0xFFFF, address + 1: value >> 16}


def make(monkeypatch, cls, key, regs, cfg=None, device=None, missing=()):
    transport = FakeTransport(regs, missing)
    monkeypatch.setattr(cls, 'TRANSPORTS', {name: (lambda c, t=transport: t)
                                            for name in cls.TRANSPORTS})
    dev = cls(FakeConfig(key, dict({'host_name': 'x', 'serial_port': 'x'}, **(cfg or {})), device))
    return dev, transport


# --- Solis ---------------------------------------------------------------------

def solis_regs(direction):
    regs = {33147: 900, 33135: direction, 33139: 71, 33116: 0, 33118: 0}
    regs.update(big(33029, 5000))
    regs.update(big(33057, 3000))
    regs.update(big(33177, 4000))
    regs.update(big(33149, 1800))
    regs.update(big(33161, 700))
    regs.update(big(33165, 650))
    return regs


@pytest.mark.parametrize('direction,power', [(0, 1.8), (1, -1.8)])
def test_solis_battery_direction(monkeypatch, direction, power):
    dev, _ = make(monkeypatch, Solis, 'solis', solis_regs(direction),
                  device={'system': 'hybrid'})
    assert dev.has_battery is True
    assert dev.battery_soc_percent == 71
    assert dev.current_power_battery_kw == pytest.approx(power)
    assert dev.total_energy_battery_charged_kwh == 700
    assert dev.total_energy_battery_discharged_kwh == 650
    assert 'fault_3_battery' in dev.fault_words


def test_solis_off_grid_never_reads_meter(monkeypatch):
    meter = [33130, 33131, 33169, 33173]
    dev, t = make(monkeypatch, Solis, 'solis', solis_regs(0),
                  device={'system': 'off_grid'}, missing=meter)
    assert not set(meter) & set(t.reads)
    assert dev.current_power_consumed_from_grid_kw == 0
    assert dev.current_power_fed_in_kw == 0
    assert dev.current_power_consumed_total_kw == pytest.approx(0.9)
    assert dev.total_energy_consumed_kwh == 4000            # inverter's load counter


# --- Sungrow -------------------------------------------------------------------

def sungrow_regs(state):
    regs = {13000: state, 13021: 2500, 13022: 640}           # wire = doc - 1
    regs.update(little(5016, 4000))
    regs.update(little(13007, 1200))
    regs.update(little(13002, 90000))                         # 9000 kWh PV
    regs.update(little(13026, 15000))                         # 1500 kWh discharged
    regs.update(little(13040, 16000))                         # 1600 kWh charged
    return regs


@pytest.mark.parametrize('state,power', [(0x02, 2.5), (0x04, -2.5), (0x00, 0.0)])
def test_sungrow_battery_direction_from_running_state(monkeypatch, state, power):
    dev, _ = make(monkeypatch, Sungrow, 'sungrow', sungrow_regs(state),
                  device={'system': 'off_grid'}, missing=[13009, 13036, 13045])
    assert dev.has_battery is True
    assert dev.battery_soc_percent == pytest.approx(64.0)
    assert dev.current_power_battery_kw == pytest.approx(power)
    assert dev.total_energy_battery_charged_kwh == pytest.approx(1600)
    assert dev.total_energy_battery_discharged_kwh == pytest.approx(1500)
    assert dev.fault_words['running_state'] == {'kind': 'state', 'value': state}
    # off-grid: 9000 produced - 1600 charged + 1500 discharged
    assert dev.total_energy_consumed_kwh == pytest.approx(8900)


# --- Growatt -------------------------------------------------------------------

def test_growatt_battery_and_off_grid(monkeypatch):
    regs = {1014: 55}
    regs.update(big(1, 30000))           # 3 kW PV
    regs.update(big(91, 50000))          # 5000 kWh
    regs.update(big(1037, 8000))         # 0.8 kW load
    regs.update(big(1009, 0))            # discharging 0
    regs.update(big(1011, 21000))        # charging 2.1 kW
    regs.update(big(1054, 3000))         # 300 kWh discharged
    regs.update(big(1058, 3500))         # 350 kWh charged
    grid = [1021, 1029, 1046, 1050]
    dev, t = make(monkeypatch, Growatt, 'growatt', regs,
                  device={'system': 'off_grid'}, missing=grid)
    assert not set(grid) & set(t.reads)
    assert dev.has_battery is True
    assert dev.current_power_battery_kw == pytest.approx(2.1)
    assert dev.battery_soc_percent == 55
    assert dev.total_energy_consumed_kwh == pytest.approx(5000 - 350 + 300)


# --- Generic behaviour ---------------------------------------------------------------

def test_auto_detect_registers_all_zero_means_no_battery(monkeypatch):
    regs = solis_regs(0)
    regs.update({33139: 0, **big(33161, 0), **big(33165, 0)})
    dev, _ = make(monkeypatch, Solis, 'solis', regs, device={'system': 'off_grid'})
    assert dev.has_battery is False                           # even off-grid
    assert dev.battery_soc_percent is None


def test_auto_detect_empty_battery_with_history(monkeypatch):
    regs = solis_regs(1)
    regs[33139] = 0                                           # empty, but used
    dev, _ = make(monkeypatch, Solis, 'solis', regs)
    assert dev.has_battery is True
    assert dev.battery_soc_percent == 0


def test_auto_detect_unreadable_battery(monkeypatch):
    dev, _ = make(monkeypatch, Solis, 'solis', solis_regs(0),
                  device={'system': 'hybrid'}, missing=[33139])
    assert dev.has_battery is False


def test_battery_read_failure_keeps_pv_data(monkeypatch):
    dev, _ = make(monkeypatch, Solis, 'solis', solis_regs(0),
                  cfg={'has_battery': True}, missing=[33161])
    assert dev.current_power_produced_kw == pytest.approx(3.0)
    assert dev.battery_soc_percent is None


def test_has_battery_false_reads_nothing(monkeypatch):
    dev, t = make(monkeypatch, Solis, 'solis', solis_regs(0),
                  cfg={'has_battery': False}, device={'system': 'hybrid'})
    assert 33139 not in t.reads
    assert 'fault_3_battery' in dev.fault_words              # inverter fault word stays


# --- GoodWe / Fronius ----------------------------------------------------------

def test_goodwe_battery_from_library_values():
    et = {'battery_soc': 80, 'battery_mode': 2, 'pbattery1': -1500,
          'e_bat_charge_total': 900.0, 'e_bat_discharge_total': 850.0}
    assert has_battery_data(et)
    assert map_battery_data(et) == {
        'battery_soc_percent': 80.0, 'battery_power_w': 1500.0,   # charging
        'total_battery_charged_kwh': 900.0, 'total_battery_discharged_kwh': 850.0}
    assert not has_battery_data({'battery_soc': 0, 'battery_mode': 0})
    assert not has_battery_data({'ppv': 100})
    es = {'battery_soc': 40, 'pbattery1': 700}                    # no totals
    assert map_battery_data(es) == {'battery_soc_percent': 40.0, 'battery_power_w': -700.0}
    words = map_fault_words({'battery_status': 1, 'error_codes': 0}, has_battery=True)
    assert words['battery_status'] == {'kind': 'state', 'value': 1}


def test_goodwe_off_grid_has_no_grid_values():
    v = map_runtime_data({'e_total': 100.0, 'ppv': 2000, 'house_consumption': 600,
                          'active_power': 999}, has_meter=False)
    assert v['grid_power_w'] == 0.0 and v['total_imported_kwh'] == 0.0
    assert v['load_power_w'] == 600


def test_fronius_battery_from_power_flow():
    flow = {"Body": {"Data": {"Site": {"P_Akku": -1200.0, "P_Load": -800.0},
                              "Inverters": {"1": {"SOC": 63.5}}}}}
    assert map_battery_flow(flow) == {'soc': 63.5, 'power_w': 1200.0, 'load_w': 800.0}
    assert map_battery_flow({"Body": {"Data": {"Site": {"P_PV": 100}}}}) is None
