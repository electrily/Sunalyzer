# Battery and off-grid support: plan

Status: phase 1 implemented (core + Deye/Sunsynk battery + dashboard).
Branched from `feature/multi-brand-inverters`, now tracking `main`.

## Done (phase 1)

- Device model: `has_battery`, `battery_soc_percent`,
  `current_power_battery_kw` (+ charging), lifetime battery charged /
  discharged and grid import (`backend/devices/modbus_common.py`).
- Deye/Sunsynk (1-phase, 3-phase LV/HV): SoC, battery power, battery
  charge/discharge totals, grid import total; `has_battery` setting.
  Registers to be confirmed on hardware with the probe tool.
- DB: new tables `ext_days|months|years|all_time` (imported, batt_charged,
  batt_discharged as _a/_b) and `battery_current`, created on every grabber
  start; original tables untouched, so existing databases need no migration.
- Stats: `device:system` = auto | on_grid | hybrid | off_grid. Grid share
  from measured import when available; off-grid has no grid/feed-in and
  values self-supply at grid price. Old data falls back to the original
  estimate.
- UI: Battery card on the dashboard (SoC bar, charging/discharging power,
  today's charge/discharge), fed-in rows hidden off-grid; EN/DE/FR.
- UI, phase 1b: battery node in the Current diagram; charged/discharged
  rows in Today and All Time; battery power + SoC series in the 24 h and
  day charts (per-minute data in `battery_real_time` / `battery_high_res`);
  history Battery card and charged/discharged bar chart; Statistics battery
  card. Everything battery-related is hidden without battery data.

## Still open (phase 2)

## Problem

Sunalyzer stores three lifetime counters (produced, consumed, fed in) and
derives everything else assuming a grid-tied system without storage:

- self-consumed = produced - fed in (`backend/server.py`, stats endpoints)
- grid import   = consumed - self-consumed

With a battery, energy charged today counts as "self-consumed" today and its
discharge tonight shows as grid import; daily grid import can go negative.
Off-grid, grid/feed-in/earnings figures are meaningless. Nothing about the
battery (SoC, charge/discharge) is stored or shown.

## Original work items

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

## Follow-up: custom currency

Prices in `config.yml` are plain numbers, but the UI shows a hard-coded `€`
(`site/index.html`: dashboard Today and All Time earnings, history
earnings - 5 places) and the template comments say "Euro". Plan: add
`prices:currency` (symbol or ISO code, default `€`), return it from the API
(e.g. in `query?type=current`), set the unit cells from JS, and format
amounts with `Intl.NumberFormat` for the chosen currency. Existing configs
without the setting keep showing `€`.

Note: savings value each self-supplied kWh at (price - revenue), the
opportunity cost of not exporting it. Systems that are not paid for export
should set `revenue_per_fed_in_kwh: 0`; the setup wizard asks for it.

