import pytest

from devices.Huawei import Huawei


class FakeConfig:
    def __init__(self, huawei, device=None):
        self.config_data = {'huawei': huawei, 'device': device or {}}


class FakeTransport:
    '''Holding registers; addresses in `missing` raise like registers the
    device does not have (no meter, no battery).'''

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

    def read_holding_registers(self, address, count):
        self.reads.append(address)
        if address in self.missing:
            raise IOError(f"illegal data address {address}")
        return [self.regs.get(address + i, 0) for i in range(count)]

    read_input_registers = read_holding_registers


def _u32(address, value):
    value &= 0xFFFFFFFF
    return {address: value >> 16, address + 1: value & 0xFFFF}


def _site(battery=True):
    regs = {32089: 0x0200}                     # device status
    regs.update(_u32(32064, 3200))             # PV 3.2 kW
    regs.update(_u32(32080, 1400))             # inverter AC output 1.4 kW
    regs.update(_u32(32106, 523400))           # 5234 kWh yield
    if battery:
        regs.update(_u32(37758, 15000))        # 15 kWh LUNA2000
        regs[37760] = 645                      # 64.5 %
        regs[37762] = 2                        # running
        regs.update(_u32(37765, 1700))         # charging 1.7 kW
        regs.update(_u32(37780, 120050))       # 1200.5 kWh charged
        regs.update(_u32(37782, 110025))       # 1100.25 kWh discharged
    return regs


METER = range(37100, 37130)


def _device(monkeypatch, regs, huawei=None, device=None, missing=()):
    transport = FakeTransport(regs, missing)
    monkeypatch.setattr(Huawei, 'TRANSPORTS', {'modbus_tcp': lambda cfg: transport})
    dev = Huawei(FakeConfig(dict({'host_name': 'x'}, **(huawei or {})), device))
    return dev, transport


def test_off_grid_with_battery(monkeypatch):
    dev, transport = _device(monkeypatch, _site(), device={'system': 'off_grid'},
                             missing=METER)
    assert dev.has_battery is True
    assert not any(37100 <= a < 37130 for a in transport.reads)  # meter never read
    assert dev.battery_soc_percent == pytest.approx(64.5)
    assert dev.current_power_battery_kw == pytest.approx(1.7)     # charging
    assert dev.total_energy_battery_charged_kwh == pytest.approx(1200.5)
    assert dev.total_energy_battery_discharged_kwh == pytest.approx(1100.25)
    # No grid: nothing bought or sold, load = inverter AC output
    assert dev.current_power_consumed_from_grid_kw == 0
    assert dev.current_power_fed_in_kw == 0
    assert dev.current_power_consumed_total_kw == pytest.approx(1.4)
    assert dev.total_energy_fed_in_kwh == 0
    assert dev.total_energy_imported_kwh == 0
    # produced 5234 - charged 1200.5 + discharged 1100.25 (no grid)
    assert dev.total_energy_consumed_kwh == pytest.approx(5234.0 - 1200.5 + 1100.25)
    assert dev.phases == 'auto'                                   # no meter to ask
    assert dev.fault_words['battery_status'] == {'kind': 'state', 'value': 2}


def test_grid_meter_false_skips_meter_on_grid(monkeypatch):
    dev, transport = _device(monkeypatch, _site(battery=False),
                             device={'system': 'on_grid', 'grid_meter': False},
                             missing=METER)
    assert not any(37100 <= a < 37130 for a in transport.reads)
    assert dev.has_battery is False
    assert dev.current_power_consumed_total_kw == pytest.approx(1.4)


def test_battery_auto_detect_without_battery(monkeypatch):
    regs = _site(battery=False)
    regs.update({37125: 1})                    # three-phase meter present
    dev, _ = _device(monkeypatch, regs, missing=range(37758, 37800))
    assert dev.has_battery is False
    assert dev.battery_soc_percent is None
    assert 'battery_status' not in dev.fault_words
    assert dev.phases == 3


def test_battery_forced_off(monkeypatch):
    dev, transport = _device(monkeypatch, _site(), huawei={'has_battery': False},
                             device={'system': 'off_grid'})
    assert dev.has_battery is False
    assert 37760 not in transport.reads


def test_invalid_has_battery():
    with pytest.raises(ValueError):
        Huawei(FakeConfig({'host_name': 'x', 'has_battery': 'maybe'}))
