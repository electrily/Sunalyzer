import json
import sqlite3
from datetime import date

import pytest

import devices.Sunsynk as sunsynk_mod
from devices.Sunsynk import Sunsynk
from devices.modbus_common import Reg
import grabber
import server


# --- Driver -------------------------------------------------------------------

class FakeConfig:
    def __init__(self, key, cfg):
        self.config_data = {key: cfg}


class FakeTransport:
    def __init__(self, regs):
        self.regs = regs

    def describe(self):
        return "fake"

    def open(self):
        pass

    def close(self):
        pass

    def read_holding_registers(self, address, count):
        return [self.regs.get(address + i, 0) for i in range(count)]


def _u32_little(address, value):
    return {address: value & 0xFFFF, address + 1: (value >> 16) & 0xFFFF}


def test_reg_with_separate_high_word():
    t = FakeTransport({78: 0x1234, 79: 0xFFFF, 80: 0x0002})
    reg = Reg(78, 'u32', 1.0, word_order='little', high_address=80)
    assert reg.read(t) == 0x00021234


def test_three_phase_battery_values(monkeypatch):
    regs = {}
    for addr, value in ((534, 172553), (524, 604), (527, 204069),
                        (522, 46834), (516, 50000), (518, 45000)):
        regs.update(_u32_little(addr, value))
    regs.update({672: 4166, 625: 11, 653: 748, 588: 58,
                 590: (-3272) & 0xFFFF})       # Deye: negative = charging
    monkeypatch.setitem(sunsynk_mod._TRANSPORTS, 'solarman',
                        lambda cfg: FakeTransport(regs))
    dev = Sunsynk(FakeConfig('sunsynk', {'phases': 3}))
    assert dev.has_battery
    assert dev.battery_soc_percent == 58
    assert dev.current_power_battery_kw == pytest.approx(3.272)   # charging
    assert dev.total_energy_battery_charged_kwh == pytest.approx(5000.0)
    assert dev.total_energy_battery_discharged_kwh == pytest.approx(4500.0)
    assert dev.total_energy_imported_kwh == pytest.approx(4683.4)


def test_has_battery_false_skips_battery(monkeypatch):
    monkeypatch.setitem(sunsynk_mod._TRANSPORTS, 'solarman',
                        lambda cfg: FakeTransport({}))
    dev = Sunsynk(FakeConfig('sunsynk', {'phases': 3, 'has_battery': False}))
    assert not dev.has_battery
    assert dev.battery_soc_percent is None
    assert dev.total_energy_imported_kwh == 0.0


# --- Statistics -------------------------------------------------------------

class StatsConfig:
    def __init__(self, system='auto'):
        self.config_data = {
            'device': {'system': system, 'start_date': date(2024, 1, 1)},
            'prices': {'price_per_grid_kwh': 0.30, 'revenue_per_fed_in_kwh': 0.10},
        }


@pytest.mark.parametrize('imported,system,expected', [
    (None, 'on_grid', (8.0, 2.0)),    # legacy: consumed - (produced - fed in)
    (5.0, 'hybrid', (5.0, 5.0)),      # measured import wins
    (5.0, 'off_grid', (10.0, 0.0)),   # nothing from the grid
    (None, 'on_grid', (8.0, 2.0)),
])
def test_split_consumption(imported, system, expected):
    assert server.split_consumption(10.0, 10.0, 2.0, imported, system) == expected


def test_split_consumption_clamps_battery_skew():
    # Battery charged from PV today: legacy formula would give negative import
    assert server.split_consumption(10.0, 4.0, 1.0, None, 'on_grid') == (4.0, 0.0)


def test_earnings_off_grid(monkeypatch):
    monkeypatch.setattr(server, 'config', StatsConfig('off_grid'))
    assert server.compute_earnings(10.0, 5.0, 'off_grid') == (0.0, pytest.approx(3.0))
    assert server.compute_earnings(10.0, 5.0, 'hybrid') == (
        pytest.approx(0.5), pytest.approx(2.0))


# --- Grabber + server on a real database ------------------------------------

class Dev:
    has_battery = True
    battery_soc_percent = 64.0
    current_power_battery_kw = -1.2


@pytest.fixture
def db_dir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'data').mkdir()
    grabber.create_new_db()
    db = grabber.Database("data/db.sqlite")
    grabber.ensure_ext_tables(db)
    return db


def _counters(db, day, produced, consumed, fed_in, imported, charged, discharged):
    for table, key in (("days", day), ("all_time", "all_time")):
        grabber.insert_historical_values(db, table, key, produced, consumed, fed_in)
        grabber.insert_ext_values(db, table, key, {
            "imported": imported, "batt_charged": charged,
            "batt_discharged": discharged})


def test_current_stats_with_battery(db_dir, monkeypatch):
    db = db_dir
    today = str(date.today())
    # Morning reading, then evening reading (lifetime counters)
    _counters(db, today, 100.0, 200.0, 10.0, 50.0, 30.0, 20.0)
    _counters(db, today, 112.0, 209.0, 11.0, 51.0, 36.0, 22.0)
    grabber.insert_current_values(db, 1.0, 0.0, 0.5, 0.5, 0.0)
    grabber.insert_battery_current(db, 64.0, -1.2)
    db.close()
    monkeypatch.setattr(server, 'config', StatsConfig())

    data = json.loads(server.get_json_data_current())

    assert data['system'] == 'hybrid'
    assert data['has_battery'] is True
    assert data['battery_soc_percent'] == 64.0
    assert data['battery_power_w'] == pytest.approx(-1200.0)
    assert data['today_battery_charged_kwh'] == pytest.approx(6.0)
    assert data['today_battery_discharged_kwh'] == pytest.approx(2.0)
    # Today: consumed 9, imported 1 -> 8 self-supplied -> 88.9 % autarky
    assert data['today_from_grid_kwh'] == pytest.approx(1.0)
    assert data['today_autarky'] == pytest.approx(8.0 / 9.0 * 100.0)
    # All time counted from 0: consumed 209, imported 51
    assert data['all_time_from_grid_kwh'] == pytest.approx(51.0)


def test_current_stats_off_grid(db_dir, monkeypatch):
    db = db_dir
    today = str(date.today())
    _counters(db, today, 10.0, 8.0, 0.0, None, None, None)
    _counters(db, today, 14.0, 11.0, 0.0, None, None, None)
    grabber.insert_current_values(db, 2.0, 0.3, 1.0, 1.3, 0.4)
    db.close()
    monkeypatch.setattr(server, 'config', StatsConfig('off_grid'))

    data = json.loads(server.get_json_data_current())

    assert data['system'] == 'off_grid'
    assert data['has_battery'] is False
    assert data['today_autarky'] == 100.0
    assert data['currently_consumed_grid_w'] == 0.0
    assert data['currently_fed_in_w'] == 0.0
    assert data['today_fed_in_kwh'] == 0.0


def test_existing_db_without_ext_tables_still_works(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'data').mkdir()
    grabber.create_new_db()          # old-style DB: no ext / battery tables
    db = grabber.Database("data/db.sqlite")
    today = str(date.today())
    grabber.insert_historical_values(db, "days", today, 5.0, 4.0, 2.0)
    grabber.insert_historical_values(db, "days", today, 9.0, 7.0, 3.0)
    grabber.insert_current_values(db, 1.0, 0.0, 0.5, 0.5, 0.5)
    db.close()
    monkeypatch.setattr(server, 'config', StatsConfig())

    data = json.loads(server.get_json_data_current())

    assert data['system'] == 'on_grid'
    assert data['has_battery'] is False
    # Legacy estimate: consumed 3 - (produced 4 - fed in 1) = 0 from grid
    assert data['today_autarky'] == 100.0
    names = {r[0] for r in sqlite3.connect('data/db.sqlite').execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    assert 'ext_days' not in names     # server never creates tables


# --- Per-minute battery data, chart merges, statistics ----------------------

def test_real_time_rows_get_battery_columns(db_dir, monkeypatch):
    db = db_dir
    grabber.insert_real_time_values(db, "10:00", 1.0, 0.5, 0.0)
    grabber.insert_battery_minute(db, "2026-01-01", "10:00", 60.0, 0.4)
    grabber.insert_real_time_values(db, "10:01", 1.1, 0.6, 0.0)
    grabber.insert_battery_minute(db, "2026-01-01", "10:01", 61.0, -0.2)
    db.close()
    monkeypatch.setattr(server, 'config', StatsConfig())

    rows = json.loads(server.get_json_data_real_time(1))

    assert rows[0][1:] == ["10:01", 1.1, 0.6, 0.0, -0.2, 61.0]   # newest first
    assert rows[1][1:] == ["10:00", 1.0, 0.5, 0.0, 0.4, 60.0]
    assert rows[2][5:] == [None, None]          # minute before battery data


def test_battery_real_time_is_trimmed(db_dir, monkeypatch):
    db = db_dir
    monkeypatch.setattr(grabber, 'NUM_REAL_TIME_VALUES', 3)
    for minute in range(5):
        grabber.insert_battery_minute(db, "2026-01-01", f"10:0{minute}", 50.0, 0.1)
    assert db.execute("SELECT COUNT(*) FROM battery_real_time")[0][0] == 3


def test_day_high_res_merges_battery_by_time(db_dir, monkeypatch):
    db = db_dir
    day = "2026-01-01"
    for t, batt in (("10:00", 0.4), ("10:01", -0.2)):
        grabber.insert_high_res_values(db, day, t, 1.0, 0.5, 0.0)
        grabber.insert_battery_minute(db, day, t, 70.0, batt)
    grabber.insert_high_res_values(db, day, "10:02", 1.0, 0.5, 0.0)   # no battery
    merged = json.loads(server.merge_battery_high_res(
        db, day, '[["10:00",1.0,0.5,0.0],["10:01",1.0,0.5,0.0],["10:02",1.0,0.5,0.0]]'))
    assert merged[0] == ["10:00", 1.0, 0.5, 0.0, 0.4, 70.0]
    assert merged[1][4] == -0.2
    assert merged[2][4:] == [None, None]
    # Other days and no data are passed through unchanged
    assert server.merge_battery_high_res(db, "2025-01-01", '[["x",1,2,3]]') == '[["x",1,2,3]]'


def test_battery_statistics(db_dir):
    db = db_dir
    for day, discharged in (("2026-01-01", (10.0, 14.0)), ("2026-01-02", (14.0, 20.5))):
        for value in discharged:
            grabber.insert_ext_values(db, "days", day, {
                "imported": None, "batt_charged": value + 5, "batt_discharged": value})
    for charged, discharged in ((0.0, 0.0), (25.0, 20.5)):
        grabber.insert_ext_values(db, "all_time", "all_time", {
            "imported": None, "batt_charged": charged, "batt_discharged": discharged})

    stats = server.get_battery_statistics(db)

    assert stats["battery_total_charged_kwh"] == pytest.approx(25.0)
    assert stats["battery_total_discharged_kwh"] == pytest.approx(20.5)
    assert stats["battery_discharge_ratio_percent"] == pytest.approx(82.0)
    assert stats["battery_avg_daily_discharged_kwh"] == pytest.approx(5.25)
    assert stats["battery_best_day_date"] == "2026-01-02"
    assert stats["battery_best_day_discharged_kwh"] == pytest.approx(6.5)


def test_battery_statistics_empty_without_data(db_dir):
    assert server.get_battery_statistics(db_dir) == {}


# --- Generator and grid meter ------------------------------------------------

def test_generator_power_read_when_configured(monkeypatch):
    regs = {667: 2400}
    monkeypatch.setitem(sunsynk_mod._TRANSPORTS, 'solarman',
                        lambda cfg: FakeTransport(regs))
    config = FakeConfig('sunsynk', {'phases': 3})
    config.config_data['device'] = {'generator': True}
    dev = Sunsynk(config)
    assert dev.has_generator
    assert dev.current_power_generator_kw == pytest.approx(2.4)


def test_generator_not_read_by_default(monkeypatch):
    monkeypatch.setitem(sunsynk_mod._TRANSPORTS, 'solarman',
                        lambda cfg: FakeTransport({667: 2400}))
    dev = Sunsynk(FakeConfig('sunsynk', {'phases': 3}))
    assert not dev.has_generator
    assert dev.current_power_generator_kw is None


@pytest.mark.parametrize('device,extra,expected', [
    ({'type': 'Deye'}, {}, True),
    ({'type': 'Deye', 'grid_meter': False}, {}, False),
    ({'type': 'Fronius'}, {'fronius': {'has_meter': False}}, False),
    ({'type': 'Fronius'}, {'fronius': {'has_meter': True}}, True),
    ({'type': 'Fronius', 'grid_meter': True}, {'fronius': {'has_meter': False}}, True),
])
def test_has_grid_meter(monkeypatch, device, extra, expected):
    cfg = StatsConfig()
    cfg.config_data['device'].update(device)
    cfg.config_data.update(extra)
    monkeypatch.setattr(server, 'config', cfg)
    assert server.has_grid_meter() is expected


def test_current_stats_report_generator_and_meter(db_dir, monkeypatch):
    db = db_dir
    today = str(date.today())
    _counters(db, today, 10.0, 8.0, 0.0, None, None, None)
    grabber.insert_current_values(db, 2.0, 0.0, 1.0, 1.0, 0.0)
    db.execute("INSERT OR REPLACE INTO generator_current VALUES ('cur', 1.5)")
    db.close()
    cfg = StatsConfig('off_grid')
    cfg.config_data['device']['generator'] = True
    monkeypatch.setattr(server, 'config', cfg)

    data = json.loads(server.get_json_data_current())

    assert data['has_generator'] is True
    assert data['generator_power_w'] == pytest.approx(1500.0)
    assert data['has_grid_meter'] is True
