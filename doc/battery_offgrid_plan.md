# Battery and off-grid support: plan

Status: not started. Branched from `feature/multi-brand-inverters`.

## Problem

Sunalyzer stores three lifetime counters (produced, consumed, fed in) and
derives everything else assuming a grid-tied system without storage:

- self-consumed = produced - fed in (`backend/server.py`, stats endpoints)
- grid import   = consumed - self-consumed

With a battery, energy charged today counts as "self-consumed" today and its
discharge tonight shows as grid import; daily grid import can go negative.
Off-grid, grid/feed-in/earnings figures are meaningless. Nothing about the
battery (SoC, charge/discharge) is stored or shown.

## Work items

1. Data model + DB
   - Device attributes: `battery_soc_percent`, `current_power_battery_kw`
     (+ charge / - discharge), `total_energy_battery_charged_kwh`,
     `total_energy_battery_discharged_kwh`, `total_energy_imported_kwh`.
   - New columns in `current`, `days`, `months`, `years`, `all_time`,
     `high_res` with a migration for existing databases (ALTER TABLE ...
     ADD COLUMN with defaults; never rewrite existing rows).
2. Config: `device:system` = `on_grid` | `hybrid` | `off_grid`.
   Drivers report `has_battery` / `has_grid_meter`.
3. Statistics (`backend/server.py`)
   - self-consumed = consumed - imported (measured), not produced - fed in.
   - Off-grid: hide grid import, feed-in, earnings, savings; autarky = 100 %.
4. UI (`site/`): battery card (SoC, power), battery series in day/history
   charts, conditional hiding of grid widgets; strings in EN/DE/FR
   (`site/js/localization.js`).
5. Drivers
   - Read battery registers in Sunsynk/Deye (1- and 3-phase), Solis,
     Huawei (LUNA2000: 37760 SoC, 37765 power), Sungrow, Growatt, GoodWe.
   - Make grid meter optional (Huawei, GoodWe currently require it).
   - Optional new off-grid families: Voltronic/Axpert (RS232/USB),
     Growatt SPF (RS485), Victron (Modbus TCP via GX), Deye off-grid.
6. Tests for migration, stats formulas per system type, each driver's
   battery mapping.

## Notes

- Verify register maps on real hardware before merging (see README).
- Large change to Sunalyzer's core: consider discussing with the upstream
  maintainer before opening a PR to BorisBrock/Sunalyzer.
