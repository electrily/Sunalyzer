# :sunny: Sunalyzer

![Python checks](https://github.com/BorisBrock/Sunalyzer/actions/workflows/python_lint.yml/badge.svg)
![Unit tests](https://github.com/BorisBrock/Sunalyzer/actions/workflows/unit_tests.yml/badge.svg)
![Docker build](https://github.com/BorisBrock/Sunalyzer/actions/workflows/docker.yml/badge.svg)

Sunalyzer is a free, open source and vendor independent solar monitoring system. It collects relevant data from your inverter/smart meter and stores them safely in a data base.

A modern and beautiful web frontend allows you to visualize the data on any device. The user interface is highly responsive and works great on any screen size, from a small smart phone to a huge PC monitor.

Sunalyzer can easily be self hosted on a Raspberry Pi or a NAS by using Docker. It works 100% offline, no cloud is involved. All your data stays under your control.

<a href="https://www.buymeacoffee.com/borisbrock" target="_blank"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" alt="Buy Me A Coffee" style="height: 60px !important;width: 217px !important;" ></a>

![Screenshot](doc/screenshot.png)

## Main Features

- 100% free and open source.
- Easy to set up and configure (e.g. on a Raspberry Pi or a NAS).
- Fully local storage of collected data. No cloud or 3rd party involved.
- Hardware vendor independent.
- Beautiful and highly dynamic user interface. Desktop and mobile friendly.
- Visualization of all important values via graphs.
- Detailled information and statistics with lots of useful information.
- High resolution historical data (1 minute resolution) is kept.
- Very compact database: roughly 15mb of storage are required per year.
- CSV download (manually or via API) of all relevant data.

## Supported Languages

Currently Sunalyzer provides an **English** and a **German** user interface. The language can be changed on the fly via the user interface.

## Supported Devices

Sunalyzer provides integrations for the following device types (inverters/smart meters):
| Brand (`device:type`)        | Single-phase                    | Three-phase                          | Local connection                                  |
| ---------------------------- | ------------------------------- | ------------------------------------ | ------------------------------------------------- |
| Fronius (`Fronius`)          | Symo/Primo/Gen24                | Symo/Gen24                           | Solar API over LAN                                |
| Sunsynk, Deye, Sol-Ark (`Sunsynk` / `Deye`) | SG01LP1, SG03LP1, SG05LP1 | SG04LP3, SG05LP3 (LV), SG01HP3, SG02HP3 (HV) | Solarman WiFi/LAN logger, RS485, Modbus TCP gateway |
| Solis / Ginlong (`Solis`)    | RHI-ES-5G, S6-EH1P              | RHI-3P-HVES-5G, S6-EH3P              | RS485, Solarman-based logger, Modbus TCP gateway  |
| Huawei (`Huawei`)            | SUN2000-KTL-L1                  | SUN2000-KTL-M1, -MB0, -MAP0          | SDongleA/B Modbus TCP, inverter WLAN, RS485       |
| Sungrow (`Sungrow`)          | SH-RS                           | SH-RT, SH-T                          | WiNet-S/S2 Modbus TCP, LAN port, RS485            |
| Growatt (`Growatt`)          | SPH, SPA                        | SPH-TL3 BH, SPA-TL3 BH               | RS485, Modbus TCP gateway                         |
| GoodWe (`GoodWe`)            | ES, EM, BP, EH, D-NS, XS, MS    | ET, BT, BH, DT, SDT                  | WiFi/LAN Kit, Kit-20, Ezlink (UDP 8899 / TCP 502) |
| Dummy (`Dummy`)              | for testing                     |                                      |                                                   |

Brand coverage follows the brands supported by popular monitoring apps (Sungrow, Huawei, Growatt, Deye, Solis), plus Sunsynk/Sol-Ark and GoodWe. Unlike those apps, Sunalyzer reads everything locally; no vendor cloud account is needed.

> **Register maps need verifying on real hardware.** The new Modbus drivers use the vendors' published register maps (or the de-facto community maps), but addresses and scales can differ by model and firmware. Run with `logging: verbose` and compare the logged values with the inverter display or vendor app before trusting the numbers. Corrections are very welcome.

### WiFi/LAN dongles (2023+ hardware)

| Dongle                                         | Works locally? | How                                                                 |
| ---------------------------------------------- | -------------- | ------------------------------------------------------------------- |
| Solarman LSW-3 / LSE-3 (Deye, Sunsynk, Sol-Ark, some Solis) | Yes | `connection: solarman`, port 8899. Find IP and serial with `python backend/tools/discover_solarman.py`. Newer firmware sometimes sends duplicate frames; `error_correction: true` (default) handles that. |
| Sunsynk E-Linter / Sunsynk Connect dongle      | No             | Cloud-only. Use RS485 (`modbus_rtu`) or an RS485 Modbus TCP gateway. |
| Huawei SDongleA-05 / SDongleB-06               | Yes            | Enable *Modbus TCP (unrestricted)* in FusionSolar, then `modbus_tcp` on port 502, unit 1. |
| Huawei inverter built-in WLAN                  | Yes            | Connect to the inverter hotspot: `192.168.200.1`, port 6607, unit 0. |
| Sungrow WiNet-S / WiNet-S2                     | Yes            | `modbus_tcp` on port 502, unit 1. Update dongle firmware if refused. |
| Solis S3-WIFI-ST                               | No             | Cloud-only. Use RS485 or a gateway alongside it.                     |
| Growatt ShineWiFi-X / ShineLAN-X               | No             | Cloud-only. Use RS485 or a gateway.                                  |
| GoodWe WiFi Kit, LAN Kit, WiFi/LAN Kit-20, Ezlink3000 | Yes     | UDP 8899 by default; newer modules also accept Modbus TCP on 502.    |

To check a new inverter before starting Sunalyzer, run `python backend/tools/probe_device.py` from the repository root. It reads the device configured in `data/config.yml` once and prints the decoded values and the raw registers behind them. It only reads, and never touches the database.

Any inverter with an RS485 Modbus port can also be reached over the network with an RS485-to-Ethernet/WiFi gateway (e.g. Elfin EW11, Waveshare) using `connection: modbus_tcp`.

Contributions for the support of additional devices are welcome. Please feel free to reach out to me or submit a pull request directly.


## Installation instructions

Sunalyzer comes as a self contained and easy to set up Docker container. Thus it can be run on various different platforms. Detailled installation instructions for the Raspberry Pi and Synology DiskStation NAS systems are provided below.

### General Instructions

1. Create a folder called *data* on your host system. This will contain the configuration file and the data base.
2. Create a configuration YAML file in this data folder. Use [this template](templates/config.yml)] as a starting point. A detailled description of the configuration elements can be found below.
3. Pull the latest version of the Sunalyzer Docker image from DockerHub.
4. Create a container based on this image.
  * The container exposes port 5000. Map this to a port on your host system.
  * The container exposes a volume called *data*. Map this to the *data* folder on your host system created in step 1.
5. Make sure your data folder is regularily backed up as it contains the data base!
6. Start the container. Done!

### Quick start: run from source on a laptop (macOS / Linux)

Handy for trying Sunalyzer on a laptop on the same network as your inverter, without Docker. You need Python 3 (on macOS: `brew install python@3.12`) and git.

```bash
git clone -b feature/multi-brand-inverters https://github.com/electrily/Sunalyzer.git
```

```bash
Sunalyzer/local_testing/run-local.sh
```

That one script does everything and can be started from any folder:

1. Creates a Python environment in `.venv` and installs the requirements (first run, or when `requirements.txt` changes).
2. On the first run, creates `data/config.yml` by asking a few questions: inverter type, system type (on-grid, hybrid with battery, or off-grid), the date the system started producing, your electricity prices (enter 0 for export revenue if you are not paid for feed-in) and time zone. For Deye, Sunsynk and Solis with a Solarman WiFi/LAN dongle, it finds the dongle on the network, fills in its IP address and logger serial, and for Deye/Sunsynk detects single- or three-phase and LV/HV from the inverter. Other inverter types get a note on which settings to fill in.
3. On later runs, finds the dongle again and updates its IP address in `data/config.yml` if the router gave it a new one. Nothing else in the config is changed.
4. Reads the inverter once and prints the values (the probe), and stops with an explanation if it can't.
5. Starts the backend (grabber) and frontend (web server), and shows the grabber log from its first line in the same terminal, with one reading (PV, load, grid, feed-in) logged per minute.

Open the address it prints (http://localhost:5001; port 5000 is taken by AirPlay on macOS). Press **Ctrl-C** once to stop everything. Your data stays in `data/db.sqlite` and is picked up again next time.

| Command | What it does |
| ------- | ------------ |
| `local_testing/run-local.sh` | Set up if needed, then run. Use this every time. |
| `local_testing/run-local.sh --reconfigure` | Back up `data/config.yml` and ask the setup questions again. |
| `local_testing/run-local.sh --no-discovery` | Skip the network search for the dongle. |
| `.venv/bin/python backend/tools/probe_device.py` | Read the inverter once and show decoded and raw values. |
| `.venv/bin/python backend/tools/discover_solarman.py 192.168.x.255` | List Solarman dongles on your network. |

Tips:
* The laptop must be on the same network as the dongle (not a phone hotspot or VPN).
* On macOS, if you see `No route to host`, allow your terminal app under **System Settings → Privacy & Security → Local Network**, then reopen it.
* Data is only collected while the laptop is awake. Run `caffeinate -i` in another terminal during longer tests.
* Logs: `data/grabber.log` and `data/server.log`. Set `logging: verbose` in `data/config.yml` to see every value read.

### Using Docker Compose

If you are using Docker Compose, create and run a *docker-compose.yml* file like this:

```yaml
services:
  sunalyzer:
    container_name: sunalyzer
    image: borisbrock/sunalyzer:latest
    restart: always
    ports:
      - "8020:5000"
    volumes:
      - /volume1/docker/sunalyzer/data:/data
```

### Detailled Installation Guide: Synology NAS

If you want to run Sunalyzer on a Synology NAS, [click here](doc/install_synology.md) for detailled installation instructions.

### Detailled Installation Guide: Raspberry Pi

If you want to run Sunalyzer on a Raspberry Pi, [click here](doc/install_raspberrypi.md) for detailled installation instructions.

## Configuration

Sunalyzer is configured via a YAML file called *config.yml*. This file has to be placed in the data folder before the container is started. An example configuration file can be found [here](templates/config.yml)].

### Configuration Settings Overview

| Setting                       | Description                                                                                         |
| ----------------------------- | --------------------------------------------------------------------------------------------------- |
| logging                       | Can be 'normal' (only basic logging) or 'verbose' (verbose logging for debug purposes).             |
| time_zone                     | The time zone that will be used to generate time stamps for logged data. E.g. "Europe/Berlin".      |
| device:type                   | Device plugin: "Fronius", "Sunsynk", "Deye", "Solis", "Huawei", "Sungrow", "Growatt", "GoodWe" or "Dummy". |
| device:start_date             | The date on which the inverter first started production (YYYY-MM-DD).                               |
| prices:price_per_grid_kwh     | Price for 1 kWh consumed from the grid (e.g. in €).                                                 |
| prices:revenue_per_fed_in_kwh | Revenue for 1 fed in kWh (e.g. in €).                                                               |
| server:ip                     | IP address of the web server. Should be set to 0.0.0.0.                                             |
| server:port                   | Port of the web server. Should be set to 5000.                                                      |
| grabber:interval_s            | Interval in seconds that the grabber will use to query the inverter/smart meter. Default is 3s.     |

Additional settings are required depending on the selected device plugin:

#### Fronius

| Setting                       | Description                                                   |
| ----------------------------- | ------------------------------------------------------------- |
| fronius::host_name            | IP address or host name of your fronius inverter.             |
| fronius::has_meter            | True/False - Is there a Fronius smart meter present?          |

#### Sunsynk

Sunsynk/Deye/Sol-Ark hybrid inverters (single- and three-phase) are read locally (no cloud) over Modbus. With `device:type: Deye` use a `deye:` block instead; the settings are the same. The transport is selected via `sunsynk::connection`:

* `solarman` – talks to the inverter's WiFi/LAN data logger (the "dongle") over TCP using the Solarman V5 protocol. This is the default and needs no extra hardware.
* `modbus_rtu` – talks directly to the inverter's RS485 port via a USB-RS485 adapter. The host serial device must be passed into the container (see below).

| Setting                       | Description                                                                                  |
| ----------------------------- | -------------------------------------------------------------------------------------------- |
| sunsynk::connection           | "solarman" (WiFi/LAN dongle), "modbus_rtu" (RS485) or "modbus_tcp" (RS485 gateway). Default "solarman". |
| sunsynk::phases               | 1 (single-phase, default) or 3 (three-phase).                                                |
| sunsynk::variant              | Three-phase only: "lv" (SG04LP3/SG05LP3, default) or "hv" (SG01HP3/SG02HP3, 10 W units).     |
| sunsynk::power_scale          | Optional override of the power register scale.                                               |
| sunsynk::error_correction     | (solarman) Tolerate duplicate frames from newer loggers. Default true.                       |
| sunsynk::mb_slave_id          | Modbus slave/unit id of the inverter. Default 1.                                             |
| sunsynk::host_name            | (solarman) IP address or host name of the WiFi/LAN data logger.                              |
| sunsynk::logger_serial        | (solarman) Serial number of the data logger (printed on the dongle).                         |
| sunsynk::port                 | (solarman) Solarman V5 TCP port. Default 8899.                                               |
| sunsynk::serial_port          | (modbus_rtu) Host serial device, e.g. /dev/ttyUSB0 (prefer /dev/serial/by-id/...).           |
| sunsynk::baudrate             | (modbus_rtu) Serial baud rate. Sunsynk default 9600.                                         |
| sunsynk::parity               | (modbus_rtu) Serial parity: N, E or O. Default N.                                            |
| sunsynk::stopbits             | (modbus_rtu) Serial stop bits. Default 1.                                                    |
| sunsynk::bytesize             | (modbus_rtu) Serial byte size. Default 8.                                                    |

> **Note on registers:** Sunsynk/Deye Modbus register addresses and scales vary by model and firmware. Sunalyzer ships with the de-facto-standard single-phase-hybrid map, but you should verify the values against your own inverter (run with `logging: verbose` to see every decoded value). The register map and references are documented at the top of [backend/devices/Sunsynk.py](backend/devices/Sunsynk.py).

> **RS485 (modbus_rtu) and Docker:** the published image does not include `pymodbus`, so build the image locally instead of pulling it (uncomment `build: .` in your compose file), pass the serial device into the container (`devices: ["/dev/ttyUSB0:/dev/ttyUSB0"]`), and grant access to it (`group_add: ["dialout"]`). See the commented RS485 section in [templates/docker-compose.yml](templates/docker-compose.yml).

#### Battery, hybrid and off-grid systems

| Setting                       | Description                                                                                       |
| ----------------------------- | ------------------------------------------------------------------------------------------------- |
| device:system                 | "auto" (default), "on_grid", "hybrid" or "off_grid". Auto picks hybrid when the device reports a battery. |
| sunsynk::has_battery          | Deye/Sunsynk only. Default true; set false for a hybrid without a battery connected.              |
| device:generator              | true if a generator is connected to the inverter (default false). Deye/Sunsynk read its power from the GEN port; the dashboard shows it in the power-flow diagram. |
| device:grid_meter             | Set false when there is no grid/smart meter or CT clamp. The dashboard then notes that grid import, feed-in and house consumption are estimates. Fronius uses `fronius:has_meter` instead. |

When the inverter reports a battery and its grid import counter (currently Deye/Sunsynk), Sunalyzer:

* shows the battery wherever energy flows are shown:
  * **Dashboard → Current**: a power-flow diagram with the inverter in the middle and solar panels, grid, battery and house connected to it. Every connection shows the direction of the power with moving dots and the power in watts (grid import purple, export blue, battery charging green, discharging red). The battery shows its state of charge and Charging / Discharging / Idle; without a battery it is left out. Off-grid the grid is left out, and a generator (`device:generator`) is shown in its place; alongside a grid the generator sits bottom-left. Without a grid meter the grid connection reads "no meter" and a note explains that the figures are estimates;
  * **Dashboard → Today / All Time**: battery charged and discharged rows, plus a **Battery** card (state of charge, charging/discharging power, today's totals);
  * **Last 24 hours** and **Course of the day** charts: battery power (above zero charging, below zero discharging) and state of charge on a second axis;
  * **History**: a Battery card per day/month/year (charged, discharged, discharged/charged ratio) and a charged/discharged bar chart;
  * **Statistics**: lifetime charged and discharged, ratio, average and highest daily discharge;
* uses the **measured grid import** for autarky, history charts and savings, instead of estimating it as consumption − (production − feed-in). The estimate is wrong with a battery, because energy stored in the battery during the day and used at night would look like grid import;
* keeps the battery and import counters in separate tables, so existing databases keep working unchanged and gain the new values from the first run of this version.

With `system: off_grid`, feed-in and grid import are treated as zero, the dashboard hides the feed-in rows, and savings value all self-supplied energy at `price_per_grid_kwh`.

#### Fault data (raw)

Sunalyzer reads each inverter's own fault, warning and status words on every reading and stores them as they are. Decoding them into vendor fault codes and recommended fixes is planned (see [doc/fault_detection_design.md](doc/fault_detection_design.md)).

| Brand | Words read | Source |
| ----- | ---------- | ------ |
| Deye / Sunsynk three-phase | operating status (500), warning words 1-2 (553-554), fault words 1-4 (555-558) | Deye three-phase Modbus protocol |
| Deye / Sunsynk single-phase | status (59), warnings (101-102), faults (103-106) | community register map, unverified |
| Huawei | device status (32089), fault code (32090), alarm words 1-3 (32008-32010) | Huawei interface definitions |
| Solis | inverter status (33095), fault words 01-05 (33116-33120), working status (33121) | Solis hybrid protocol, unverified |
| Sungrow | work state (5038), fault/alarm code (5045), documented addresses | SG protocol, to be confirmed on SH |
| Growatt | inverter status (input 0), fault code (input 105) | model dependent, unverified |
| GoodWe | work mode, error codes, warning code, diagnose result | `goodwe` library |
| Fronius | StatusCode and ErrorCode from the Solar API | Solar API device status |

* A fault register that cannot be read is skipped; it never interrupts power monitoring.
* `data/db.sqlite` keeps the latest value of every word (`fault_words_current`) and a log of every change (`fault_word_changes`, last 10,000 changes). Changes are also written to `data/grabber.log`.
* `query?type=faults&limit=100` returns the words (decimal and hex), the most recent changes and the number of non-zero fault and warning words; `query?type=current` includes those two counts.
* `backend/tools/probe_device.py` prints the raw words and the registers behind them, for checking against the inverter display.
* The dashboard shows the inverter's health next to its title: **Inverter OK** (green outline), **Inverter warning** (amber) when a warning word is non-zero, or **Inverter fault** (red) when a fault word is, with the time it changed. The inverter in the power-flow diagram gets a pulsing alert and outline, and the browser tab title starts with ⚠. Clicking the badge opens a panel listing the active words (hex and decimal) and when each changed. Nothing is shown for inverters that report no fault data.

#### Battery data from the inverter

Every supported inverter brand can report its battery: Sunalyzer reads what the **inverter** reports about the connected battery, whatever battery it is, so it works the same for hybrid and off-grid systems.

| Brand | State of charge | Battery power | Lifetime charged / discharged | Battery error data |
| ----- | --------------- | ------------- | ----------------------------- | ------------------ |
| Deye / Sunsynk | 184 (1-ph), 588 (3-ph) | 190 / 590 | 72-75 / 516-519 | fault and warning words |
| Huawei | 37760 | 37765 | 37780 / 37782 | battery status 37762 |
| Solis | 33139 | 33149, direction 33135 | 33161 / 33165 | fault word 03 (battery) |
| Sungrow SH | 13023 | 13022, direction from running state 13001 | 13041 / 13027 | running state 13001 |
| Growatt SPH | 1014 | charge 1011 - discharge 1009 | 1058 / 1054 | fault code |
| GoodWe | `battery_soc` | `pbattery1` | `e_bat_charge_total` / `e_bat_discharge_total` (ET) | `battery_status` |
| Fronius Gen24 | `SOC` | `P_Akku` | not reported (live values only) | `ErrorCode` |

Register numbers are the documented addresses; Solis, Sungrow and Growatt battery registers are unverified on hardware.

* `<brand>:has_battery`: `auto` (default), `true` or `false`. Auto checks on the first reading whether the inverter reports battery data (state of charge above 0, or energy charged or discharged); set `true` for a brand-new battery that has never been used. Deye/Sunsynk default to `true`.
* A battery value that cannot be read is skipped and logged; PV and grid data keep coming.
* Off-grid (`device:system: off_grid`) or without a grid meter (`device:grid_meter: false`), no grid registers are read: grid import and export are zero, and the house load comes from the inverter's load value.
* Where the inverter reports no consumption counter, consumption follows the energy balance: produced + imported − exported − charged + discharged.

#### Modbus TCP settings (Huawei, Sungrow, gateways)

When `connection` is `modbus_tcp`, these settings apply to any Modbus device block:

| Setting            | Description                                                                 |
| ------------------ | --------------------------------------------------------------------------- |
| host_name          | IP address of the dongle, inverter LAN port or RS485 gateway.               |
| port               | TCP port. Default 502.                                                      |
| mb_slave_id        | Modbus unit id. Default 1.                                                  |
| connect_delay_s    | Wait after connecting before the first request. Default 1 for Huawei, else 0. |

RS485 (`modbus_rtu`) uses the same `serial_port`, `baudrate`, `parity`, `stopbits` and `bytesize` settings as described for Sunsynk.

#### Solis

| Setting                 | Description                                                                     |
| ----------------------- | ------------------------------------------------------------------------------- |
| solis::connection       | "modbus_rtu" (default), "solarman" or "modbus_tcp".                             |
| solis::phases           | 1 or 3. Single- and three-phase hybrids share the same registers.               |
| solis::invert_grid_power | Set true if import and export appear swapped. Default false.                   |

#### Huawei

| Setting                 | Description                                                                     |
| ----------------------- | ------------------------------------------------------------------------------- |
| huawei::connection      | "modbus_tcp" (default) or "modbus_rtu".                                         |
| huawei::phases          | "auto" (default, reads the meter type), 1 or 3.                                 |
| huawei::has_battery     | "auto" (default: detected from the LUNA2000's rated capacity), true or false.   |

A Huawei power meter (DTSU666-H or DDSU666-H) provides the grid import/export values. Off-grid systems (`device:system: off_grid`) and setups without a meter (`device:grid_meter: false`) don't read the meter: grid import and export are zero and the house load is the inverter's AC output.

The battery values come from the inverter's own energy-storage registers (see "Battery data from the inverter" below).

#### Sungrow

| Setting                 | Description                                                                     |
| ----------------------- | ------------------------------------------------------------------------------- |
| sungrow::connection     | "modbus_tcp" (default) or "modbus_rtu".                                         |
| sungrow::phases         | 1 (SH-RS) or 3 (SH-RT).                                                         |

#### Growatt

| Setting                 | Description                                                                     |
| ----------------------- | ------------------------------------------------------------------------------- |
| growatt::connection     | "modbus_rtu" (default) or "modbus_tcp".                                         |
| growatt::phases         | 1 or 3 (TL3 models).                                                            |

#### GoodWe

| Setting                 | Description                                                                     |
| ----------------------- | ------------------------------------------------------------------------------- |
| goodwe::host_name       | IP address of the WiFi/LAN communication module.                                |
| goodwe::port            | 8899 (UDP, default) or 502 (Modbus TCP on newer modules).                       |
| goodwe::phases          | 1 or 3.                                                                         |
| goodwe::family          | Optional inverter family (ET, EH, BT, ES, EM, DT, D-NS, XS ...). Auto-detected. |
| goodwe::comm_addr       | Optional Modbus address. Default: the library's per-family default.            |

GoodWe grid-tie models (DT, D-NS, XS, MS) need a GoodWe smart meter for import/export values.

## Deveopment Environment

Sunalyzer is currently being developed using the following tools and libraries:
* **Operating system**: Arch Linux
* **Development Environment**: Visual Studio Code
* **Programming languages**: Python 3.12, JavaScript, HTML
* **Database**: SQlite
* **Frameworks**: Bootstrap, Chart.js, hammer.js, Fontawesome
* **DevOps**: flake8, pytest, htmlhint, ESlint
* **Deployment**: Docker
