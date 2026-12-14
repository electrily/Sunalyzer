'''Reads the configured device once and prints what Sunalyzer would record,
plus the raw register words behind each value (Modbus devices). Use it to
check a new inverter before starting the grabber: it only reads, never
writes, and does not touch the database.

Usage (from the repository root):
    python backend/tools/probe_device.py [path/to/config.yml]
'''
import importlib
import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from config import Config  # noqa: E402
from devices.modbus_common import DATA_FIELDS, Reg  # noqa: E402


def _iter_regs(obj, name=''):
    '''Yields (name, Reg) pairs from a register map dict / list / Reg.'''
    if isinstance(obj, Reg):
        yield name, obj
    elif isinstance(obj, dict):
        for key, value in obj.items():
            yield from _iter_regs(value, key)
    elif isinstance(obj, (list, tuple)):
        for i, value in enumerate(obj):
            yield from _iter_regs(value, f"{name}[{i}]")


def dump_registers(device):
    '''Prints raw words and decoded values for Modbus based devices.'''
    module = sys.modules[type(device).__module__]
    reg_map = getattr(device, 'registers', None) or getattr(module, 'REGISTERS', None)
    transport = getattr(device, 'transport', None)
    if not reg_map or transport is None:
        return
    print("\nRaw registers:")
    transport.open()
    try:
        for name, reg in _iter_regs(reg_map):
            # Meter registers the driver does not use (off-grid / no meter)
            if name.startswith('meter_') and getattr(device, 'has_meter', True) is False:
                continue
            read = (transport.read_input_registers if reg.table == 'input'
                    else transport.read_holding_registers)
            try:
                words = read(reg.address, reg.count)
                print(f"  {name:<14} {reg.table:<7} {reg.address:>6} "
                      f"{reg.kind:<4} words={list(words)} -> {reg.decode(words):g}")
            except Exception as e:
                print(f"  {name:<14} {reg.table:<7} {reg.address:>6} ERROR {e}")
    finally:
        transport.close()


def dump_battery_registers(device):
    '''Prints battery registers kept outside the main map (e.g. Huawei).'''
    module = sys.modules[type(device).__module__]
    registers = getattr(module, 'BATTERY_REGISTERS', None)
    if registers and getattr(device, 'has_battery', False):
        dump_registers_map(device, registers, "Battery registers:")


def dump_fault_registers(device):
    '''Prints the fault registers of drivers that keep them outside their
    main register map (all Modbus drivers except Deye/Sunsynk).'''
    fault_registers = getattr(device, 'fault_registers', None)
    reg_map = getattr(device, 'registers', None) or {}
    if not callable(fault_registers) or 'faults' in reg_map:
        return
    registers = fault_registers()
    if registers:
        dump_registers_map(device, registers, "Raw fault registers:")


def dump_registers_map(device, reg_map, heading):
    transport = device.transport
    print("\n" + heading)
    transport.open()
    try:
        for name, reg in _iter_regs(reg_map):
            read = (transport.read_input_registers if reg.table == 'input'
                    else transport.read_holding_registers)
            try:
                words = read(reg.address, reg.count)
                print(f"  {name:<14} {reg.table:<7} {reg.address:>6} "
                      f"{reg.kind:<4} words={list(words)} -> {reg.decode(words):g}")
            except Exception as e:
                print(f"  {name:<14} {reg.table:<7} {reg.address:>6} ERROR {e}")
    finally:
        transport.close()


def main():
    config_file = sys.argv[1] if len(sys.argv) > 1 else "data/config.yml"
    config = Config(config_file)
    logging.basicConfig(level=config.log_level,
                        format='%(levelname)s: %(message)s')
    device_name = config.config_data['device']['type']
    module = importlib.import_module("devices." + device_name)
    device = getattr(module, device_name)(config)

    print(f"\n{device_name}: phases={getattr(device, 'phases', '?')} "
          f"variant={getattr(device, 'variant', '-')} "
          f"power_scale={getattr(device, 'power_scale', '-')}")
    for field in DATA_FIELDS:
        print(f"  {field:<38} {getattr(device, field):10.3f}")
    words = getattr(device, 'fault_words', None)
    if words:
        print("\nFault, warning and status words (raw):")
        for name, word in words.items():
            print(f"  {name:<20} {word['kind']:<8} {word['value']:>10}  "
                  f"0x{word['value']:04X}")
    elif hasattr(device, 'fault_words'):
        print("\nFault words: not reported by this device")
    dump_registers(device)
    dump_battery_registers(device)
    dump_fault_registers(device)


if __name__ == '__main__':
    main()
