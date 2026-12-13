import json

import pytest

import devices.Sunsynk as sunsynk_mod
from devices.Sunsynk import Sunsynk
from devices.modbus_common import FaultReg, INPUT, read_fault_words
from devices.GoodWe import map_fault_words
from devices.Fronius import map_device_status
import grabber
import server


class FakeConfig:
    def __init__(self, key, cfg):
        self.config_data = {key: cfg}


class FakeTransport:
    '''Serves holding registers; addresses in `broken` raise like a device
    that does not implement them.'''

    def __init__(self, regs, broken=()):
        self.regs = regs
        self.broken = set(broken)

    def describe(self):
        return "fake"

    def open(self):
        pass

    def close(self):
        pass

    def read_holding_registers(self, address, count):
        if address in self.broken:
            raise IOError(f"illegal data address {address}")
        return [self.regs.get(address + i, 0) for i in range(count)]

    read_input_registers = read_holding_registers


# --- Drivers ------------------------------------------------------------------

def _deye(monkeypatch, regs, broken=()):
    monkeypatch.setitem(sunsynk_mod._TRANSPORTS, 'solarman',
                        lambda cfg: FakeTransport(regs, broken))
    return Sunsynk(FakeConfig('sunsynk', {'phases': 3}))


def test_deye_three_phase_fault_words(monkeypatch):
    dev = _deye(monkeypatch, {500: 3, 553: 0x0002, 555: 0x0040, 558: 0x8000})
    w = dev.fault_words
    assert w['run_state'] == {'kind': 'state', 'value': 3}
    assert w['warning_1'] == {'kind': 'warning', 'value': 2}
    assert w['fault_1']['value'] == 0x0040 and w['fault_1']['kind'] == 'fault'
    assert w['fault_4']['value'] == 0x8000
    assert set(w) == {'run_state', 'warning_1', 'warning_2',
                      'fault_1', 'fault_2', 'fault_3', 'fault_4'}


def test_failing_fault_registers_do_not_break_power_data(monkeypatch):
    regs = {672: 3000, 653: 1000, 500: 2}
    dev = _deye(monkeypatch, regs, broken=range(553, 559))
    assert dev.current_power_produced_kw == pytest.approx(3.0)   # power intact
    assert set(dev.fault_words) == {'run_state'}                  # rest skipped


def test_read_fault_words_none_when_nothing_readable():
    regs = {'a': FaultReg('fault', 10), 'b': FaultReg('state', 11, table=INPUT)}
    assert read_fault_words(FakeTransport({}, broken={10, 11}), regs, 'X') is None


def test_fault_reg_rejects_unknown_kind():
    with pytest.raises(ValueError):
        FaultReg('alarm', 1)


def test_goodwe_fault_words():
    words = map_fault_words({'work_mode': 1, 'error_codes': 0x200,
                             'warning_code': 0, 'ppv': 100})
    assert words == {'work_mode': {'kind': 'state', 'value': 1},
                     'error_codes': {'kind': 'fault', 'value': 0x200},
                     'warning_code': {'kind': 'warning', 'value': 0}}
    assert map_fault_words({'ppv': 100}) is None


def test_fronius_device_status():
    body = {"Body": {"Data": {"DeviceStatus": {"StatusCode": 7, "ErrorCode": 0}}}}
    assert map_device_status(body) == {
        'status_code': {'kind': 'state', 'value': 7},
        'error_code': {'kind': 'fault', 'value': 0}}
    assert map_device_status({"Body": {"Data": {}}}) is None
    assert map_device_status(None) is None


# --- Storage and API ------------------------------------------------------------

@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'data').mkdir()
    grabber.create_new_db()
    database = grabber.Database("data/db.sqlite")
    grabber.ensure_ext_tables(database)
    return database


def _words(state, fault):
    return {'run_state': {'kind': 'state', 'value': state},
            'fault_1': {'kind': 'fault', 'value': fault},
            'warning_1': {'kind': 'warning', 'value': 0}}


def test_changes_logged_only_when_values_change(db):
    grabber.insert_fault_words(db, _words(2, 0), "2026-12-13 10:00:00")
    grabber.insert_fault_words(db, _words(2, 0), "2026-12-13 10:00:05")
    grabber.insert_fault_words(db, _words(4, 0x40), "2026-12-13 10:00:10")
    rows = db.execute("SELECT time, name, old_value, new_value "
                      "FROM fault_word_changes ORDER BY ID")
    # first sighting of 3 words, then 2 real changes
    assert len(rows) == 5
    assert rows[3:] == [("2026-12-13 10:00:10", "run_state", 2, 4),
                        ("2026-12-13 10:00:10", "fault_1", 0, 0x40)]
    current = dict(db.execute("SELECT name, value FROM fault_words_current"))
    assert current == {'run_state': 4, 'fault_1': 0x40, 'warning_1': 0}


def test_change_log_is_trimmed(db, monkeypatch):
    monkeypatch.setattr(grabber, 'MAX_FAULT_WORD_CHANGES', 4)
    for i in range(10):
        grabber.insert_fault_words(db, {'fault_1': {'kind': 'fault', 'value': i}},
                                   f"t{i}")
    assert db.execute("SELECT COUNT(*) FROM fault_word_changes")[0][0] == 4


def test_faults_endpoint(db):
    grabber.insert_fault_words(db, _words(2, 0), "2026-12-13 10:00:00")
    grabber.insert_fault_words(db, _words(4, 0x10000), "2026-12-13 10:01:00")
    db.close()

    data = json.loads(server.get_json_data_faults(2))

    assert data['supported'] is True
    assert data['active_fault_words'] == 1
    assert data['active_warning_words'] == 0
    fault = next(w for w in data['words'] if w['name'] == 'fault_1')
    assert fault['hex'] == '0x00010000'
    assert len(data['changes']) == 2                      # limit
    assert data['changes'][0]['new_hex'] in ('0x0004', '0x00010000')


def test_faults_endpoint_without_fault_data(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'data').mkdir()
    grabber.create_new_db()                               # old-style database
    data = json.loads(server.get_json_data_faults(100))
    assert data == {"state": "ok", "supported": False, "status": None,
                    "status_since": None, "active_fault_words": 0,
                    "active_warning_words": 0, "words": [], "changes": []}


@pytest.mark.parametrize('fault,warning,expected', [
    (0, 0, 'ok'), (0, 4, 'warning'), (0x40, 4, 'fault')])
def test_fault_status(db, fault, warning, expected):
    words = {'run_state': {'kind': 'state', 'value': 2},
             'fault_1': {'kind': 'fault', 'value': 0},
             'warning_1': {'kind': 'warning', 'value': 0}}
    grabber.insert_fault_words(db, words, "2026-12-13 10:00:00")
    words['fault_1']['value'], words['warning_1']['value'] = fault, warning
    words['run_state']['value'] = 4                       # state not counted
    grabber.insert_fault_words(db, words, "2026-12-13 10:05:00")
    status, since = server.get_fault_status(db, server.get_fault_words(db))
    assert status == expected
    # since = last fault/warning change; the first sighting does not count
    assert since == (None if expected == 'ok' else "2026-12-13 10:05:00")


def test_fault_status_none_without_fault_data(db):
    assert server.get_fault_status(db, []) == (None, None)
