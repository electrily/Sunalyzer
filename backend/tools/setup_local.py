'''Prepares data/config.yml for running Sunalyzer locally.

First run (no data/config.yml yet): copies templates/config.yml and asks a
few questions (device, start date, prices). For Solarman-dongle devices
(Deye, Sunsynk, Solis) it discovers the dongle on the network and, for
Deye/Sunsynk, detects single-/three-phase and LV/HV from the inverter.

Later runs: re-discovers the dongle and updates host_name if its IP address
changed (e.g. after a router restart). Nothing else in the config is touched.

Usage (from anywhere):
    python backend/tools/setup_local.py [--reconfigure] [--no-discovery]
'''
import argparse
import datetime
import os
import re
import shutil
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'backend'))
sys.path.insert(0, os.path.dirname(__file__))

import yaml  # noqa: E402

from discover_solarman import discover, local_ip  # noqa: E402

CONFIG = os.path.join(ROOT, 'data', 'config.yml')
TEMPLATE = os.path.join(ROOT, 'templates', 'config.yml')

DEVICE_TYPES = ['Deye', 'Sunsynk', 'Solis', 'Huawei', 'Sungrow', 'Growatt',
                'GoodWe', 'Fronius', 'Dummy']
SOLARMAN_DEVICES = {'Deye', 'Sunsynk', 'Solis'}

# Deye/Sunsynk holding register 0 ("device type") -> (phases, variant)
DEYE_DEVICE_TYPES = {3: (1, 'lv'), 5: (3, 'lv'), 6: (3, 'hv')}

LOCAL_PORT = 5001  # macOS uses 5000 for AirPlay Receiver


# -----------------------------------------------------------------------------
# Comment-preserving YAML line editing
# -----------------------------------------------------------------------------

def _format(value):
    if isinstance(value, str) and (value == '' or ' ' in value or ':' in value
                                   or '/' in value):
        return f'"{value}"'
    return str(value)


def set_top(text, key, value):
    '''Sets a top-level "key: value", keeping any trailing comment.'''
    pattern = re.compile(rf'^({re.escape(key)}:\s*)([^#\n]*?)(\s*#.*)?$', re.M)
    if not pattern.search(text):
        return f"{key}: {_format(value)}\n" + text
    return pattern.sub(lambda m: f"{m.group(1)}{_format(value)}"
                       f"{m.group(3) or ''}", text, count=1)


def _block_span(lines, block):
    '''Returns (start, end) line indexes of an uncommented top-level block.'''
    for i, line in enumerate(lines):
        if re.match(rf'^{re.escape(block)}:\s*(#.*)?$', line):
            end = i + 1
            while end < len(lines) and (lines[end].startswith((' ', '\t'))
                                        or not lines[end].strip()):
                end += 1
            # Do not swallow trailing blank lines
            while end > i + 1 and not lines[end - 1].strip():
                end -= 1
            return i, end
    return None


def has_block(text, block):
    return _block_span(text.splitlines(), block) is not None


def set_in_block(text, block, key, value):
    '''Sets "key: value" inside a top-level block, keeping comments.'''
    lines = text.splitlines()
    span = _block_span(lines, block)
    if span is None:
        raise KeyError(f"block '{block}' not found")
    start, end = span
    pattern = re.compile(rf'^(\s+{re.escape(key)}:\s*)([^#]*?)(\s*#.*)?$')
    for i in range(start + 1, end):
        m = pattern.match(lines[i])
        if m:
            lines[i] = f"{m.group(1)}{_format(value)}{m.group(3) or ''}"
            break
    else:
        lines.insert(end, f"  {key}: {_format(value)}")
    return "\n".join(lines) + "\n"


def add_block(text, block, values, before="# Electricity prices."):
    '''Adds a new top-level block (before the prices section).'''
    body = f"{block}:\n" + "".join(
        f"  {k}: {_format(v)}\n" for k, v in values.items()) + "\n"
    idx = text.find(before)
    if idx < 0:
        return text.rstrip("\n") + "\n\n" + body
    return text[:idx] + body + text[idx:]


# -----------------------------------------------------------------------------
# Discovery and detection
# -----------------------------------------------------------------------------

def broadcast_address():
    ip = local_ip()
    return f"{ip.rsplit('.', 1)[0]}.255" if ip else '255.255.255.255'


def find_loggers():
    '''Discovers Solarman loggers; returns [] on network errors.'''
    address = broadcast_address()
    print(f"Searching for Solarman data loggers via {address} ...")
    try:
        return discover(address)
    except OSError as e:
        print(f"  Discovery failed: {e}")
        print("  On macOS, allow your terminal app under System Settings > "
              "Privacy & Security > Local Network.")
        return []


def choose_logger(loggers, configured_serial=None, interactive=True):
    '''Picks the logger to use. Prefers the configured serial.'''
    if configured_serial is not None:
        for logger in loggers:
            if logger['serial'] == int(configured_serial):
                return logger
        return None
    if len(loggers) == 1:
        return loggers[0]
    if len(loggers) > 1 and interactive:
        for i, logger in enumerate(loggers, 1):
            print(f"  {i}) {logger['ip']}  serial {logger['serial']}")
        idx = ask_int("Which data logger?", 1, 1, len(loggers))
        return loggers[idx - 1]
    return None


def detect_deye_model(logger):
    '''Reads Deye/Sunsynk register 0. Returns (phases, variant) or None.'''
    from devices.modbus_common import SolarmanTransport
    transport = SolarmanTransport({'host_name': logger['ip'],
                                   'logger_serial': logger['serial']})
    try:
        transport.open()
        device_type = transport.read_holding_registers(0, 1)[0]
    except Exception as e:
        print(f"  Could not read the inverter type: {e}")
        return None
    finally:
        transport.close()
    result = DEYE_DEVICE_TYPES.get(device_type)
    if result:
        phases, variant = result
        kind = "single-phase" if phases == 1 else f"three-phase {variant.upper()}"
        print(f"  Detected a {kind} hybrid inverter (device type {device_type}).")
    else:
        print(f"  Unknown inverter device type {device_type}.")
    return result


# -----------------------------------------------------------------------------
# Prompts
# -----------------------------------------------------------------------------

def ask(question, default=None, validate=None):
    while True:
        suffix = f" [{default}]" if default is not None else ""
        answer = input(f"{question}{suffix}: ").strip()
        if not answer and default is not None:
            answer = str(default)
        if not answer:
            continue
        if validate is None:
            return answer
        try:
            return validate(answer)
        except ValueError as e:
            print(f"  {e}")


def ask_int(question, default, low, high):
    def check(value):
        n = int(value)
        if not low <= n <= high:
            raise ValueError(f"enter a number from {low} to {high}")
        return n
    return ask(question, default, check)


def _date(value):
    datetime.date.fromisoformat(value)
    return value


def _yes_no(value):
    value = value.strip().lower()
    if value in ('y', 'yes', 'true', '1'):
        return True
    if value in ('n', 'no', 'false', '0'):
        return False
    raise ValueError("enter yes or no")


def _system(value):
    value = value.lower().replace('-', '_')
    if value not in ('on_grid', 'hybrid', 'off_grid'):
        raise ValueError("enter on_grid, hybrid or off_grid")
    return value


def _float(value):
    return float(value)


def system_time_zone():
    try:
        return os.path.realpath('/etc/localtime').split('zoneinfo/')[1]
    except (IndexError, OSError):
        return 'Europe/Berlin'


# -----------------------------------------------------------------------------
# Main flows
# -----------------------------------------------------------------------------

def wizard(discovery=True):
    print("No data/config.yml yet - let's create one.\n")
    text = open(TEMPLATE, encoding='utf-8').read()

    print("Device types: " + ", ".join(DEVICE_TYPES))
    device = ask("Inverter type", 'Deye',
                 lambda v: next(t for t in DEVICE_TYPES if t.lower() == v.lower()))
    section = device.lower()
    text = set_in_block(text, 'device', 'type', device)

    if device in SOLARMAN_DEVICES and discovery:
        logger = choose_logger(find_loggers())
        if logger is None:
            print("  No data logger found automatically.")
            logger = {'ip': ask("Data logger IP address"),
                      'serial': ask("Data logger serial (SN on the dongle)",
                                    validate=int)}
        else:
            print(f"  Using data logger {logger['ip']} (serial {logger['serial']}).")
        values = {'connection': 'solarman', 'host_name': logger['ip'],
                  'logger_serial': logger['serial'], 'port': 8899,
                  'mb_slave_id': 1}
        detected = detect_deye_model(logger) if device in ('Deye', 'Sunsynk') else None
        if detected:
            values['phases'], values['variant'] = detected
        else:
            values['phases'] = ask_int("Phases (1 or 3)", 1, 1, 3)
            if device in ('Deye', 'Sunsynk') and values['phases'] == 3:
                values['variant'] = ask("Battery variant (lv or hv)", 'lv')
        text = add_block(text, section, values)
    elif device not in ('Dummy',):
        print(f"\n  Note: fill in the '{section}:' settings for your connection "
              f"(see the commented example in data/config.yml and README.md).")

    # Deye/Sunsynk models supported here are all battery hybrids.
    default_system = 'hybrid' if device in ('Deye', 'Sunsynk') else 'on_grid'
    system = ask("System type (on_grid, hybrid = with battery, off_grid)",
                 default_system, _system)
    text = set_in_block(text, 'device', 'system', system)
    # A generator is common off-grid and on hybrids with a GEN port.
    if system in ('off_grid', 'hybrid'):
        text = set_in_block(text, 'device', 'generator', ask(
            "Generator connected to the inverter? (yes/no)", 'no', _yes_no))
    # Fronius has its own has_meter setting; for other on-grid inverters
    # without a grid/smart meter the dashboard shows a note.
    if system != 'off_grid' and device != 'Fronius':
        if not ask("Grid (smart) meter / CT clamp installed? (yes/no)", 'yes', _yes_no):
            text = set_in_block(text, 'device', 'grid_meter', False)

    today = datetime.date.today().isoformat()
    text = set_in_block(text, 'device', 'start_date',
                        ask("Date the system started producing (YYYY-MM-DD)",
                            today, _date))
    text = set_in_block(text, 'prices', 'price_per_grid_kwh',
                        ask("Price you pay per kWh from the grid", 0.0, _float))
    text = set_in_block(text, 'prices', 'revenue_per_fed_in_kwh',
                        ask("Revenue per kWh fed into the grid (0 if you are "
                            "not paid for export)", 0.0, _float))
    text = set_top(text, 'time_zone', ask("Time zone", system_time_zone()))
    text = set_top(text, 'logging', 'normal')
    text = set_in_block(text, 'server', 'port', LOCAL_PORT)

    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    with open(CONFIG, 'w', encoding='utf-8') as f:
        f.write(text)
    print(f"\nWrote {os.path.relpath(CONFIG, ROOT)}. Edit it any time; "
          "run with --reconfigure to start over.")


def refresh(discovery=True):
    '''Updates the dongle IP in an existing config if it changed.'''
    with open(CONFIG, encoding='utf-8') as f:
        text = f.read()
    config = yaml.safe_load(text)
    device = config['device']['type']
    section = device.lower()
    settings = config.get(section) or {}
    default_conn = 'solarman' if device in ('Deye', 'Sunsynk') else None
    if (not discovery or device not in SOLARMAN_DEVICES
            or settings.get('connection', default_conn) != 'solarman'):
        return
    serial = settings.get('logger_serial')
    if serial is None:
        return
    logger = choose_logger(find_loggers(), configured_serial=serial)
    if logger is None:
        print(f"  Data logger {serial} did not answer discovery; "
              f"keeping host_name {settings.get('host_name')}.")
        return
    if logger['ip'] == str(settings.get('host_name')):
        print(f"  Data logger {serial} is at {logger['ip']} (unchanged).")
        return
    print(f"  Data logger {serial} moved: {settings.get('host_name')} -> "
          f"{logger['ip']}. Updating data/config.yml.")
    text = set_in_block(text, section, 'host_name', logger['ip'])
    with open(CONFIG, 'w', encoding='utf-8') as f:
        f.write(text)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--reconfigure', action='store_true',
                        help='back up data/config.yml and run the questions again')
    parser.add_argument('--no-discovery', action='store_true',
                        help='do not search the network for data loggers')
    args = parser.parse_args(argv)
    discovery = not args.no_discovery

    if args.reconfigure and os.path.exists(CONFIG):
        backup = CONFIG + datetime.datetime.now().strftime('.%Y%m%d-%H%M%S.bak')
        shutil.copy(CONFIG, backup)
        os.remove(CONFIG)
        print(f"Backed up the old config to {os.path.relpath(backup, ROOT)}")

    if not os.path.exists(CONFIG):
        if not sys.stdin.isatty():
            sys.exit("data/config.yml is missing; run this in a terminal to "
                     "answer the setup questions.")
        wizard(discovery)
    else:
        refresh(discovery)


if __name__ == '__main__':
    main()
