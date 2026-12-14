import pytest

import devices.Sunsynk as sunsynk_mod
import devices.Huawei as huawei_mod
import devices.Growatt as growatt_mod
from devices.modbus_common import Reg, apply_readings, parse_phases
from devices.Sunsynk import Sunsynk
from devices.Deye import Deye
from devices.Solis import Solis
from devices.Huawei import Huawei
from devices.Sungrow import Sungrow
from devices.Growatt import Growatt
from devices.GoodWe import map_runtime_data
from tools.discover_solarman import parse_reply


class FakeConfig:
    def __init__(self, key, cfg):
        self.config_data = {key: cfg}


class FakeTransport:
    '''Serves canned holding/input registers; missing ones read as 0.'''

    def __init__(self, holding=None, inputs=None):
        self.holding = holding or {}
        self.inputs = inputs or {}

    def describe(self):
        return "fake"

    def open(self):
        pass

    def close(self):
        pass

    def read_holding_registers(self, address, count):
        return [self.holding.get(address + i, 0) for i in range(count)]

    def read_input_registers(self, address, count):
        return [self.inputs.get(address + i, 0) for i in range(count)]


def _u32_big(address, value):
    return {address: (value >> 16) & 0xFFFF, address + 1: value & 0xFFFF}


def _u32_little(address, value):
    return {address: value & 0xFFFF, address + 1: (value >> 16) & 0xFFFF}


def _s(value, bits=16):
    return value & ((1 << bits) - 1)


def _patch(monkeypatch, cls, transport):
    '''Makes every connection of cls return the given fake transport.'''
    patched = {name: (lambda cfg, t=transport: t) for name in cls.TRANSPORTS}
    monkeypatch.setattr(cls, 'TRANSPORTS', patched)


# --- Core ---------------------------------------------------------------------

def test_reg_decoding():
    assert Reg(0, 's16').decode([0xFFFF]) == -1
    assert Reg(0, 'u32', word_order='big').decode([1, 2]) == 65538
    assert Reg(0, 'u32', word_order='little').decode([2, 1]) == 65538
    assert Reg(0, 's32').decode([0xFFFF, 0xFF38]) == -200
    assert Reg(0, 'u32', 0.1).decode([0, 15]) == pytest.approx(1.5)


def test_apply_readings_consumption_accounts_for_battery():
    class D:
        pass
    d = D()
    apply_readings(d, 'Test', total_produced_kwh=100, total_fed_in_kwh=0,
                   total_imported_kwh=0, pv_power_w=0, grid_power_w=0,
                   total_battery_charged_kwh=30, total_battery_discharged_kwh=25)
    assert d.total_energy_consumed_kwh == pytest.approx(95)   # 5 kWh still stored


def test_apply_readings_derives_consumption():
    class D:
        pass
    d = D()
    apply_readings(d, 'Test', total_produced_kwh=100, total_fed_in_kwh=40,
                   total_imported_kwh=30, pv_power_w=3000, grid_power_w=-1000)
    assert d.total_energy_consumed_kwh == pytest.approx(90)
    assert d.current_power_fed_in_kw == pytest.approx(1.0)
    assert d.current_power_consumed_total_kw == pytest.approx(2.0)
    assert d.current_power_consumed_from_pv_kw == pytest.approx(2.0)


@pytest.mark.parametrize('value', [2, 'two', None])
def test_parse_phases_rejects_invalid(value):
    with pytest.raises(ValueError):
        parse_phases({'phases': value}, 'X')


def test_parse_phases_auto_only_where_allowed():
    assert parse_phases({}, 'X', allow_auto=True) == 'auto'
    assert parse_phases({}, 'X') == 1
    with pytest.raises(ValueError):
        parse_phases({'phases': 'auto'}, 'X')


# --- Deye / Sunsynk three-phase ----------------------------------------------

def _three_phase_regs(scale_div=1):
    regs = {}
    regs.update(_u32_little(534, 12345))   # PV 1234.5 kWh
    regs.update(_u32_little(524, 5000))    # export 500 kWh
    regs.update(_u32_little(527, 8000))    # load 800 kWh
    regs.update({672: 3000 // scale_div, 673: 2000 // scale_div,
                 625: _s(-1500 // scale_div), 653: 3500 // scale_div})
    return regs


@pytest.mark.parametrize('cls,key', [(Sunsynk, 'sunsynk'), (Deye, 'deye')])
def test_three_phase_lv(monkeypatch, cls, key):
    monkeypatch.setitem(sunsynk_mod._TRANSPORTS, 'solarman',
                        lambda cfg: FakeTransport(holding=_three_phase_regs()))
    dev = cls(FakeConfig(key, {'connection': 'solarman', 'phases': 3}))
    assert dev.total_energy_produced_kwh == pytest.approx(1234.5)
    assert dev.total_energy_fed_in_kwh == pytest.approx(500)
    assert dev.total_energy_consumed_kwh == pytest.approx(800)
    assert dev.current_power_produced_kw == pytest.approx(5.0)
    assert dev.current_power_fed_in_kw == pytest.approx(1.5)
    assert dev.current_power_consumed_total_kw == pytest.approx(3.5)


def test_three_phase_hv_scales_power(monkeypatch):
    monkeypatch.setitem(sunsynk_mod._TRANSPORTS, 'solarman',
                        lambda cfg: FakeTransport(holding=_three_phase_regs(10)))
    dev = Sunsynk(FakeConfig('sunsynk', {'phases': 3, 'variant': 'hv'}))
    assert dev.current_power_produced_kw == pytest.approx(5.0)
    assert dev.current_power_fed_in_kw == pytest.approx(1.5)


def test_sunsynk_invalid_variant():
    with pytest.raises(ValueError):
        Sunsynk(FakeConfig('sunsynk', {'phases': 3, 'variant': 'mv'}))


# --- Solis --------------------------------------------------------------------

@pytest.mark.parametrize('phases', [1, 3])
def test_solis_export(monkeypatch, phases):
    regs = {}
    regs.update(_u32_big(33029, 2000))
    regs.update(_u32_big(33057, 4000))
    regs.update(_u32_big(33130, 1500))      # +1500 W export
    regs[33147] = 2500
    regs.update(_u32_big(33169, 300))
    regs.update(_u32_big(33173, 900))
    regs.update(_u32_big(33177, 1400))
    _patch(monkeypatch, Solis, FakeTransport(inputs=regs))
    dev = Solis(FakeConfig('solis', {'phases': phases}))
    assert dev.total_energy_produced_kwh == 2000
    assert dev.total_energy_consumed_kwh == 1400
    assert dev.current_power_fed_in_kw == pytest.approx(1.5)
    assert dev.current_power_consumed_from_grid_kw == 0
    assert dev.current_power_consumed_total_kw == pytest.approx(2.5)


# --- Huawei -------------------------------------------------------------------

@pytest.mark.parametrize('meter_type,phases', [(0, 1), (1, 3)])
def test_huawei_auto_phase_and_import(monkeypatch, meter_type, phases):
    regs = {37125: meter_type}
    regs.update(_u32_big(32064, 800))
    regs.update(_u32_big(32080, 750))
    regs.update(_u32_big(32106, 1000000))          # 10000.00 kWh
    regs.update(_u32_big(37113, _s(-1250, 32)))    # importing 1250 W
    regs.update(_u32_big(37119, 400000))           # 4000 kWh exported
    regs.update(_u32_big(37121, 250000))           # 2500 kWh imported
    _patch(monkeypatch, Huawei, FakeTransport(holding=regs))
    dev = Huawei(FakeConfig('huawei', {'host_name': 'x'}))
    assert dev.phases == phases
    assert dev.total_energy_produced_kwh == pytest.approx(10000)
    assert dev.total_energy_consumed_kwh == pytest.approx(8500)
    assert dev.current_power_consumed_from_grid_kw == pytest.approx(1.25)
    assert dev.current_power_consumed_total_kw == pytest.approx(2.0)
    assert dev.current_power_consumed_from_pv_kw == pytest.approx(0.75)


def test_huawei_tcp_defaults_to_connect_delay():
    t = huawei_mod._TRANSPORTS['modbus_tcp']({'host_name': 'h'})
    assert t.connect_delay_s == 1.0 and t.port == 502


# --- Sungrow ------------------------------------------------------------------

def test_sungrow_little_endian_doc_offsets(monkeypatch):
    regs = {}
    regs.update(_u32_little(5016, 6000))
    regs.update(_u32_little(13007, 2000))
    regs.update(_u32_little(13009, 4000))      # exporting 4 kW
    regs.update(_u32_little(13002, 75000))     # 7500 kWh
    regs.update(_u32_little(13036, 10000))     # 1000 kWh
    regs.update(_u32_little(13045, 50000))     # 5000 kWh
    _patch(monkeypatch, Sungrow, FakeTransport(inputs=regs))
    dev = Sungrow(FakeConfig('sungrow', {'host_name': 'x', 'phases': 3}))
    assert dev.total_energy_produced_kwh == pytest.approx(7500)
    assert dev.total_energy_consumed_kwh == pytest.approx(3500)
    assert dev.current_power_produced_kw == pytest.approx(6.0)
    assert dev.current_power_fed_in_kw == pytest.approx(4.0)


# --- Growatt ------------------------------------------------------------------

def test_growatt_import(monkeypatch):
    regs = {}
    regs.update(_u32_big(1, 5000))         # 500 W PV
    regs.update(_u32_big(91, 30000))       # 3000 kWh
    regs.update(_u32_big(1021, 12000))     # 1200 W import
    regs.update(_u32_big(1037, 17000))     # 1700 W load
    regs.update(_u32_big(1046, 9000))
    regs.update(_u32_big(1050, 11000))
    _patch(monkeypatch, Growatt, FakeTransport(inputs=regs))
    dev = Growatt(FakeConfig('growatt', {'serial_port': '/dev/null'}))
    assert dev.current_power_consumed_from_grid_kw == pytest.approx(1.2)
    assert dev.current_power_consumed_from_pv_kw == pytest.approx(0.5)
    assert dev.total_energy_consumed_kwh == pytest.approx(3000 + 900 - 1100)


def test_growatt_rejects_solarman():
    assert 'solarman' not in growatt_mod._TRANSPORTS


# --- GoodWe -------------------------------------------------------------------

def test_goodwe_et_mapping():
    data = {'ppv': 4200, 'active_power': 1000, 'pgrid': 333,
            'house_consumption': 3200, 'e_total': 5000.0,
            'e_total_exp': 2000.0, 'e_total_imp': 700.0,
            'e_load_total': 3600.0, 'meter_e_total_exp': 2100.0}
    v = map_runtime_data(data)
    assert v['grid_power_w'] == -1000          # export uses active_power
    assert v['total_fed_in_kwh'] == 2100.0     # meter preferred
    assert v['total_consumed_kwh'] == 3600.0


def test_goodwe_dt_without_load_total():
    data = {'ppv': 1000, 'meter_active_power': -500, 'e_total': 100.0,
            'meter_e_total_exp': 40.0, 'meter_e_total_imp': 25.0}
    v = map_runtime_data(data)
    assert v['grid_power_w'] == 500
    assert v['total_imported_kwh'] == 25.0
    assert 'total_consumed_kwh' not in v


# --- Solarman discovery -------------------------------------------------------

def test_parse_discovery_reply():
    assert parse_reply(b"192.168.1.20,ACCF23AABBCC,2712345678") == {
        'ip': '192.168.1.20', 'mac': 'ACCF23AABBCC', 'serial': 2712345678}
    assert parse_reply(b"garbage") is None
