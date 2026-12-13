import builtins

import yaml

import tools.setup_local as setup


TEMPLATE = open(setup.TEMPLATE, encoding='utf-8').read()


def test_set_top_keeps_comment():
    text = 'logging: verbose   # normal or verbose\ntime_zone: "Europe/Berlin"\n'
    text = setup.set_top(text, 'logging', 'normal')
    text = setup.set_top(text, 'time_zone', 'Asia/Colombo')
    assert 'logging: normal   # normal or verbose' in text
    assert yaml.safe_load(text)['time_zone'] == 'Asia/Colombo'


def test_set_in_block_only_touches_that_block():
    text = setup.set_in_block(TEMPLATE, 'server', 'port', 5001)
    data = yaml.safe_load(text)
    assert data['server']['port'] == 5001
    # Commented example blocks keep their own "port:" lines
    assert '#  port:          8899' in text
    assert '# Port for the web server' in text


def test_add_block_before_prices():
    text = setup.add_block(TEMPLATE, 'deye', {'host_name': '10.0.0.5', 'phases': 3})
    data = yaml.safe_load(text)
    assert data['deye'] == {'host_name': '10.0.0.5', 'phases': 3}
    assert text.index('deye:') < text.index('# Electricity prices.')
    assert setup.has_block(text, 'deye') and not setup.has_block(TEMPLATE, 'deye')


def test_choose_logger_prefers_configured_serial():
    loggers = [{'ip': '1.1.1.1', 'serial': 1}, {'ip': '2.2.2.2', 'serial': 2}]
    assert setup.choose_logger(loggers, configured_serial=2)['ip'] == '2.2.2.2'
    assert setup.choose_logger(loggers, configured_serial=3) is None
    assert setup.choose_logger(loggers[:1])['serial'] == 1
    assert setup.choose_logger(loggers, interactive=False) is None


def _use_tmp_config(monkeypatch, tmp_path):
    path = tmp_path / 'data' / 'config.yml'
    monkeypatch.setattr(setup, 'CONFIG', str(path))
    return path


def test_wizard_creates_deye_config(monkeypatch, tmp_path):
    path = _use_tmp_config(monkeypatch, tmp_path)
    logger = {'ip': '192.168.8.148', 'serial': 3112750470, 'mac': 'x'}
    monkeypatch.setattr(setup, 'find_loggers', lambda: [logger])
    monkeypatch.setattr(setup, 'detect_deye_model', lambda lg: (3, 'lv'))
    answers = iter(['Deye', '', 'no', '', '2024-11-01', '45.5', '27', 'Asia/Colombo'])
    monkeypatch.setattr(builtins, 'input', lambda prompt: next(answers))

    setup.wizard()

    data = yaml.safe_load(path.read_text())
    assert data['device']['type'] == 'Deye'
    assert data['device']['system'] == 'hybrid'      # default for Deye
    assert data['device']['generator'] is False
    assert 'grid_meter' not in data['device']         # meter: default yes
    assert str(data['device']['start_date']) == '2024-11-01'
    assert data['deye']['host_name'] == '192.168.8.148'
    assert data['deye']['logger_serial'] == 3112750470
    assert (data['deye']['phases'], data['deye']['variant']) == (3, 'lv')
    assert data['prices'] == {'price_per_grid_kwh': 45.5,
                              'revenue_per_fed_in_kwh': 27.0}
    assert data['time_zone'] == 'Asia/Colombo'
    assert data['server']['port'] == 5001
    assert data['logging'] == 'normal'


def test_refresh_updates_moved_logger_ip(monkeypatch, tmp_path):
    path = _use_tmp_config(monkeypatch, tmp_path)
    path.parent.mkdir()
    text = setup.set_in_block(TEMPLATE, 'device', 'type', 'Deye')
    text = setup.add_block(text, 'deye', {'connection': 'solarman',
                                          'host_name': '192.168.8.148',
                                          'logger_serial': 3112750470})
    path.write_text(text)
    monkeypatch.setattr(setup, 'find_loggers', lambda: [
        {'ip': '192.168.8.150', 'serial': 3112750470, 'mac': 'x'}])

    setup.refresh()

    assert yaml.safe_load(path.read_text())['deye']['host_name'] == '192.168.8.150'


def test_refresh_leaves_config_alone_when_logger_missing(monkeypatch, tmp_path):
    path = _use_tmp_config(monkeypatch, tmp_path)
    path.parent.mkdir()
    text = setup.set_in_block(TEMPLATE, 'device', 'type', 'Deye')
    text = setup.add_block(text, 'deye', {'host_name': '192.168.8.148',
                                          'logger_serial': 3112750470})
    path.write_text(text)
    monkeypatch.setattr(setup, 'find_loggers', lambda: [])

    setup.refresh()

    assert path.read_text() == text


def test_wizard_system_type_for_other_brands(monkeypatch, tmp_path):
    path = _use_tmp_config(monkeypatch, tmp_path)
    answers = iter(['Huawei', 'off-grid', 'yes', '2024-01-01', '0.3', '0', 'UTC'])
    monkeypatch.setattr(builtins, 'input', lambda prompt: next(answers))

    setup.wizard()

    device = yaml.safe_load(path.read_text())['device']
    assert device['system'] == 'off_grid'
    assert device['generator'] is True
    assert 'grid_meter' not in device                 # not asked off-grid


def test_wizard_on_grid_without_meter(monkeypatch, tmp_path):
    path = _use_tmp_config(monkeypatch, tmp_path)
    answers = iter(['Huawei', 'on_grid', 'no', '2024-01-01', '0.3', '0', 'UTC'])
    monkeypatch.setattr(builtins, 'input', lambda prompt: next(answers))

    setup.wizard()

    device = yaml.safe_load(path.read_text())['device']
    assert device['grid_meter'] is False
    assert 'generator' in device and device['generator'] is False  # template default
