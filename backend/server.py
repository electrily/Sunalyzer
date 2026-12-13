import json
from datetime import date
import logging
import traceback
from flask import Flask, request, send_from_directory, make_response
from flask_compress import Compress

# Project imports
from config import Config
from database import Database
import version


# Globals
config = None


# Main Flask web server application
app = Flask(__name__)
Compress(app)


# Converts the given rows to a CSV string
def rows_to_csv(rows):
    '''Converts the given rows to a CSV string.'''
    # Header
    csv = "date;production;consumption;feed_in\n"
    # Data
    for row in rows:
        csv += row[0]  # Date
        csv += ";"
        csv += str(row[2] - row[1])  # Production
        csv += ";"
        csv += str(row[4] - row[3])  # Consumption
        csv += ";"
        csv += str(row[6] - row[5])  # Feed-in
        csv += "\n"
    return csv


@app.route('/')
# Serves the index.html
def get_index():
    '''Serves the index.html.'''
    return send_from_directory("../site", "index.html")


@app.route('/<path:path>')
# Serves all other static files
def get_file(path):
    '''Serves all other static files.'''
    return send_from_directory("../site", path)


@app.route('/csv')
# Returns a .csv export from the database
def get_csv():
    '''Returns a .csv export from the database.'''
    try:
        # Gather parameters
        _table = request.args['table']
        _date = request.args.get('date', "")

        # Gather CSV contents
        rows = None
        db = Database("data/db.sqlite")

        # Build and execute query
        query = f"SELECT * FROM {_table}"
        if len(_date) > 0:
            query += f" WHERE date LIKE '{_date}%'"
        rows = db.execute(query)

        # Build file name
        file_name = (
            f"Sunalyzer_{_date}.csv" if len(_date) > 0
            else "Sunalyzer_All.csv")

        # Convert rows to CSV
        csv = rows_to_csv(rows)

        # Build HTML response
        response = make_response(csv)
        cd = f"attachment; filename={file_name}"
        response.headers["Content-Disposition"] = cd
        response.mimetype = "text/csv"
        return response

    except Exception:
        logging.exception("Bad CSV request")
        exception_string = traceback.print_exc()
        data = {"state": "error", "message": exception_string}
        return json.dumps(data), 404


# -----------------------------------------------------------------------------
# Battery, grid import and off-grid support
# -----------------------------------------------------------------------------

SYSTEM_TYPES = ("on_grid", "hybrid", "off_grid")


def table_exists(db, name):
    rows = db.execute("SELECT name FROM sqlite_master "
                      "WHERE type='table' AND name=?", (name,))
    return len(rows) > 0


def get_battery_current(db):
    '''Latest battery state as (soc, power_kw), or None without battery.'''
    if not table_exists(db, "battery_current"):
        return None
    rows = db.execute("SELECT soc, power_kw FROM battery_current "
                      "WHERE date='cur'")
    return rows[0] if rows else None


def get_system_type(db):
    '''device:system from the config: on_grid, hybrid or off_grid.
    Default ("auto" or missing): hybrid if battery data exists.'''
    value = str(config.config_data['device'].get('system', 'auto')).lower()
    if value in SYSTEM_TYPES:
        return value
    return "hybrid" if get_battery_current(db) is not None else "on_grid"


def has_grid_meter():
    '''False when the setup has no grid (smart) meter, so grid import,
    feed-in and house consumption cannot be measured. Set explicitly with
    device:grid_meter; Fronius uses its own fronius:has_meter.'''
    device = config.config_data['device']
    if 'grid_meter' in device:
        return bool(device['grid_meter'])
    if device.get('type') == 'Fronius':
        return bool((config.config_data.get('fronius') or {}).get('has_meter', True))
    return True


def get_generator_power_w(db):
    '''Latest generator power in W, or None when not reported.'''
    if not table_exists(db, "generator_current"):
        return None
    rows = db.execute("SELECT power_kw FROM generator_current WHERE date='cur'")
    if not rows or rows[0][0] is None:
        return None
    return rows[0][0] * 1000.0


def hex_word(value):
    '''0x-formatted fault word: 4 digits, or 8 for 32-bit values.'''
    return f"0x{value:08X}" if value > 0xFFFF else f"0x{value:04X}"


def get_fault_words(db):
    '''Latest raw fault, warning and status words (see grabber).'''
    if not table_exists(db, "fault_words_current"):
        return []
    rows = db.execute("SELECT name, kind, value, updated "
                      "FROM fault_words_current ORDER BY name")
    return [{"name": r[0], "kind": r[1], "value": r[2],
             "hex": hex_word(r[2]), "updated": r[3]} for r in rows]


def count_active_words(words):
    '''Number of non-zero fault and warning words (states not counted).'''
    return {kind: sum(1 for w in words if w["kind"] == kind and w["value"])
            for kind in ("fault", "warning")}


def get_fault_status(db, words):
    '''Overall inverter health from the raw words: "fault" if any fault
    word is non-zero, else "warning" if any warning word is, else "ok";
    None when the device reports no fault data. Also returns the time of
    the latest fault/warning word change (when the status last moved).'''
    if not words:
        return None, None
    active = count_active_words(words)
    status = ("fault" if active["fault"] else
              "warning" if active["warning"] else "ok")
    since = None
    if table_exists(db, "fault_word_changes"):
        rows = db.execute("SELECT time FROM fault_word_changes "
                          "WHERE kind IN ('fault', 'warning') "
                          "AND old_value IS NOT NULL "
                          "ORDER BY ID DESC LIMIT 1")
        since = rows[0][0] if rows else None
    return status, since


def get_json_data_faults(limit):
    '''Raw fault data: current words and the most recent changes.'''
    db = Database("data/db.sqlite")
    words = get_fault_words(db)
    changes = []
    if table_exists(db, "fault_word_changes"):
        rows = db.execute("SELECT time, name, kind, old_value, new_value "
                          "FROM fault_word_changes ORDER BY ID DESC LIMIT ?",
                          (int(limit),))
        changes = [{"time": r[0], "name": r[1], "kind": r[2],
                    "old_value": r[3], "new_value": r[4],
                    "old_hex": None if r[3] is None else hex_word(r[3]),
                    "new_hex": hex_word(r[4])} for r in rows]
    active = count_active_words(words)
    status, since = get_fault_status(db, words)
    return json.dumps({
        "state": "ok",
        "supported": len(words) > 0,
        "status": status,
        "status_since": since,
        "active_fault_words": active["fault"],
        "active_warning_words": active["warning"],
        "words": words,
        "changes": changes,
    })


def get_ext_values(db, table, date_string):
    '''Per-period grid import and battery charge/discharge (kWh).
    Values are None where the device did not report them.'''
    result = {"imported": None, "batt_charged": None, "batt_discharged": None}
    ext_table = "ext_" + table
    if not table_exists(db, ext_table):
        return result
    rows = db.execute(f"SELECT * FROM {ext_table} WHERE date=?",
                      (date_string,))
    if rows:
        row = rows[0]
        for i, name in enumerate(result):
            a, b = row[1 + 2 * i], row[2 + 2 * i]
            if a is not None and b is not None:
                result[name] = b - a
    return result


def merge_battery_high_res(db, day_string, high_res_json):
    '''Appends [battery_kw, soc] to each [time, produced, consumed,
    fed_in] entry of a day, matched by time. Unchanged without battery data.'''
    if not high_res_json or not table_exists(db, "battery_high_res"):
        return high_res_json
    rows = db.execute("SELECT hrvalues FROM battery_high_res WHERE date=?",
                      (day_string,))
    if not rows or not rows[0][0]:
        return high_res_json
    battery = {entry[0]: entry[1:]
               for entry in json.loads("[" + rows[0][0].rstrip(",") + "]")}
    merged = [entry + battery.get(entry[0], [None, None])
              for entry in json.loads(high_res_json)]
    return json.dumps(merged)


def split_consumption(produced, consumed, fed_in, imported, system):
    '''Splits consumption into (self-supplied, from grid) in kWh.

    Self-supplied covers PV directly and via the battery. With a measured
    grid import (hybrids) that is used; off-grid nothing comes from the grid;
    otherwise the original estimate consumed - (produced - fed in) is used,
    which is only right without a battery.'''
    if system == "off_grid":
        from_grid = 0.0
    elif imported is not None:
        from_grid = imported
    else:
        from_grid = consumed - (produced - fed_in)
    from_grid = max(0.0, min(from_grid, consumed))
    return consumed - from_grid, from_grid


def compute_earnings(consumed_self, fed_in, system):
    '''Returns (earned from feed-in, saved by self-supply).'''
    price = float(config.config_data['prices']['price_per_grid_kwh'])
    revenue = float(config.config_data['prices']['revenue_per_fed_in_kwh'])
    if system == "off_grid":
        # Nothing can be sold; self-supplied energy is valued at grid price.
        return 0.0, consumed_self * price
    return fed_in * revenue, consumed_self * (price - revenue)


def autarky_percent(consumed_self, consumed):
    return consumed_self / consumed * 100.0 if consumed > 0 else 100.0


# Returns JSON response containing current data
def get_json_data_current():
    '''Returns JSON response containing current data'''
    db = Database("data/db.sqlite")
    system = get_system_type(db)
    off_grid = system == "off_grid"
    # Current
    rows_cur = db.execute("SELECT * FROM current")
    # All time
    rows_all = db.execute("SELECT * FROM all_time")
    produced_total = rows_all[0][2] - rows_all[0][1]
    consumed_total = rows_all[0][4] - rows_all[0][3]
    fed_in_total = 0.0 if off_grid else rows_all[0][6] - rows_all[0][5]
    ext_all = get_ext_values(db, "all_time", "all_time")
    self_all, grid_all = split_consumption(
        produced_total, consumed_total, fed_in_total, ext_all["imported"], system)

    # Today
    day_string = str(date.today())
    rows_today = db.execute(f"SELECT * FROM days WHERE date='{day_string}'")
    produced_today = rows_today[0][2] - rows_today[0][1]
    consumed_today = rows_today[0][4] - rows_today[0][3]
    fed_in_today = 0.0 if off_grid else rows_today[0][6] - rows_today[0][5]
    ext_today = get_ext_values(db, "days", day_string)
    self_today, grid_today = split_consumption(
        produced_today, consumed_today, fed_in_today, ext_today["imported"], system)

    # Earnings
    earned_total, saved_total = compute_earnings(self_all, fed_in_total, system)
    earned_today, saved_today = compute_earnings(self_today, fed_in_today, system)

    battery = get_battery_current(db)
    fault_words = get_fault_words(db)
    active_words = count_active_words(fault_words)
    fault_status, fault_status_since = get_fault_status(db, fault_words)

    # Build response data
    data = {
        "state": "ok",
        "system": system,
        "has_battery": battery is not None,
        "has_grid_meter": has_grid_meter(),
        "has_generator": bool(config.config_data['device'].get('generator', False)),
        "generator_power_w": get_generator_power_w(db),
        "active_fault_words": active_words["fault"],
        "active_warning_words": active_words["warning"],
        "fault_status": fault_status,
        "fault_status_since": fault_status_since,
        "currently_produced_w": rows_cur[0][1] * 1000.0,  # kW -> W
        "currently_consumed_grid_w": 0.0 if off_grid else rows_cur[0][2] * 1000.0,
        "currently_consumed_pv_w": rows_cur[0][3] * 1000.0,  # kW -> W
        "currently_consumed_total_w": rows_cur[0][4] * 1000.0,  # kW -> W
        "currently_fed_in_w": 0.0 if off_grid else rows_cur[0][5] * 1000.0,
        "all_time_produced_kwh": produced_total,
        "all_time_consumed_kwh": consumed_total,
        "all_time_fed_in_kwh": fed_in_total,
        "all_time_from_grid_kwh": grid_all,
        "all_time_earned": (earned_total + saved_total),
        "all_time_autarky": autarky_percent(self_all, consumed_total),
        "today_produced_kwh": produced_today,
        "today_consumed_kwh": consumed_today,
        "today_fed_in_kwh": fed_in_today,
        "today_from_grid_kwh": grid_today,
        "today_earned": (earned_today + saved_today),
        "today_autarky": autarky_percent(self_today, consumed_today),
    }
    if battery is not None:
        soc, power_kw = battery
        data.update({
            "battery_soc_percent": soc,
            "battery_power_w": None if power_kw is None else power_kw * 1000.0,
            "today_battery_charged_kwh": ext_today["batt_charged"],
            "today_battery_discharged_kwh": ext_today["batt_discharged"],
            "all_time_battery_charged_kwh": ext_all["batt_charged"],
            "all_time_battery_discharged_kwh": ext_all["batt_discharged"],
        })
    return json.dumps(data)


# Returns JSON response containing available years
def get_json_data_statistics():
    '''Returns JSON response containing inverter statistics.'''
    # Date based data
    start_date = config.config_data['device']['start_date']
    num_days = (date.today() - start_date).days
    # Averages
    db = Database("data/db.sqlite")
    rows_all_time = db.execute("SELECT * FROM all_time")
    total_production_kwh = rows_all_time[0][2]
    average_production_kwhpd = total_production_kwh / num_days
    # Best day
    rows_best_day = db.execute(
        "SELECT date, MAX(produced_b-produced_a) AS produced_kwh FROM days")
    # Best month
    rows_best_month = db.execute(
        "SELECT date, MAX(produced_b-produced_a) AS produced_kwh FROM months")
    # Best year
    rows_best_year = db.execute(
        "SELECT date, MAX(produced_b-produced_a) AS produced_kwh FROM years")
    # Highest production
    rows_highest_prod = db.execute(
        "SELECT * FROM highscores WHERE type IS 'production'")
    # Assemble result data set
    data = {
        "state": "ok",
        "start_of_operation": str(start_date),
        "days_of_operation": num_days,
        "average_daily_production_kwh": average_production_kwhpd,
        "best_day_date": rows_best_day[0][0],
        "best_day_production_kwh": rows_best_day[0][1],
        "best_month_date": rows_best_month[0][0],
        "best_month_production_kwh": rows_best_month[0][1],
        "best_year_date": rows_best_year[0][0],
        "best_year_production_kwh": rows_best_year[0][1],
        "highest_production_w": rows_highest_prod[0][2] * 1000.0,
        "highest_production_date": rows_highest_prod[0][1],
    }
    data.update(get_battery_statistics(db))
    return json.dumps(data)


def get_battery_statistics(db):
    '''Lifetime battery figures for the statistics page ({} without data).'''
    totals = get_ext_values(db, "all_time", "all_time")
    if totals["batt_charged"] is None or totals["batt_discharged"] is None:
        return {}
    days = db.execute(
        "SELECT date, batt_discharged_b - batt_discharged_a AS discharged "
        "FROM ext_days WHERE batt_discharged_a IS NOT NULL "
        "AND batt_discharged_b IS NOT NULL")
    result = {
        "battery_total_charged_kwh": totals["batt_charged"],
        "battery_total_discharged_kwh": totals["batt_discharged"],
        "battery_discharge_ratio_percent": (
            totals["batt_discharged"] / totals["batt_charged"] * 100.0
            if totals["batt_charged"] > 0 else None),
        "battery_days_recorded": len(days),
        "battery_avg_daily_discharged_kwh": (
            sum(d[1] for d in days) / len(days) if days else None),
    }
    if days:
        best = max(days, key=lambda d: d[1])
        result["battery_best_day_date"] = best[0]
        result["battery_best_day_discharged_kwh"] = best[1]
    return result


# Returns JSON response containing available years
def get_json_data_dates():
    '''Returns JSON response containing available years.'''
    db = Database("data/db.sqlite")
    rows = db.execute("SELECT min(date) FROM years")
    data = {
        "state": "ok",
        "year_min": rows[0][0],
        "year_max": int(date.today().strftime("%Y")),
    }
    return json.dumps(data)


# Returns JSON response containing history details
def get_json_data_history_details(table, date_search_string):
    '''Returns JSON response containing history details.'''
    db = Database("data/db.sqlite")
    if len(date_search_string) > 0:
        rows = db.execute(
            f"SELECT * FROM {table} WHERE date LIKE '{date_search_string}%'")
    else:
        rows = db.execute(
            f"SELECT * FROM {table}")
    # Build results
    system = get_system_type(db)
    data = []
    for row in rows:
        produced = row[2] - row[1]
        consumed = row[4] - row[3]
        fed_in = 0.0 if system == "off_grid" else row[6] - row[5]
        ext = get_ext_values(db, table, row[0])
        consumed_self, from_grid = split_consumption(
            produced, consumed, fed_in, ext["imported"], system)
        data.append({
            "date": row[0],
            "produced_self": produced - fed_in,
            "produced_feed_in": fed_in,
            "consumed_from_pv": consumed_self,
            "consumed_from_grid": from_grid,
            "battery_charged": ext["batt_charged"],
            "battery_discharged": ext["batt_discharged"],
        })
    return json.dumps(data)


# Returns JSON response containing monthly data for a year
def get_json_data_real_time(hours):
    '''Returns JSON response containing monthly data for a year.'''
    num_results = int(hours) * 60
    db = Database("data/db.sqlite")
    rows = db.execute(f"SELECT * FROM real_time "
                      f"ORDER BY ID DESC LIMIT {num_results}")
    # Battery minutes are written together with real_time, so the newest
    # N rows of both tables line up. Appends [battery_kw, soc] (or nulls
    # for minutes before battery data existed).
    if table_exists(db, "battery_real_time"):
        batt = db.execute(f"SELECT power_kw, soc FROM battery_real_time "
                          f"ORDER BY ID DESC LIMIT {num_results}")
        rows = [list(row) + (list(batt[i]) if i < len(batt) else [None, None])
                for i, row in enumerate(rows)]
    return json.dumps(rows)


# Returns JSON response containing historical data
def get_json_data_history(table, search_date):
    '''Returns JSON response containing historical data.'''
    db = Database("data/db.sqlite")
    rows = db.execute(f"SELECT * FROM {table} WHERE date='{search_date}'")
    # No data?
    if not rows:
        data = {
            "state": "nodata"
        }
        return json.dumps(data)
    # Compute data from sqlite columns
    system = get_system_type(db)
    produced = rows[0][2] - rows[0][1]
    consumed = rows[0][4] - rows[0][3]
    fed_in = 0.0 if system == "off_grid" else rows[0][6] - rows[0][5]
    ext = get_ext_values(db, table, search_date)
    consumed_self, consumed_grid = split_consumption(
        produced, consumed, fed_in, ext["imported"], system)
    consumed_total = consumed_self + consumed_grid

    if consumed_total > 0:
        consumed_self_rel = (consumed_self / consumed_total) * 100.0
        consumed_grid_rel = (consumed_grid / consumed_total) * 100.0
    else:
        consumed_self_rel = 100.0
        consumed_grid_rel = 0.0

    # Compute usage of the produced energy (used on site incl. battery
    # storage vs. fed in)
    used_on_site = max(produced - fed_in, 0.0)
    if produced > 0:
        usage_fed_in_rel = fed_in / produced * 100.0
        usage_self_consumed_rel = used_on_site / produced * 100.0
    else:
        usage_fed_in_rel = 0.0
        usage_self_consumed_rel = 100.0

    # Compute earnings
    earned, saved = compute_earnings(consumed_self, fed_in, system)

    # High resolution data (only for days)
    daily_high_res_data = ""
    if table == "days":
        rows = db.execute(f"SELECT * FROM high_res WHERE date='{search_date}'")
        if rows:
            hrdata = rows[0][1]
            if hrdata[-1] == ',':
                hrdata = hrdata[:-1]
            daily_high_res_data = "[" + hrdata + "]"
            daily_high_res_data = merge_battery_high_res(
                db, search_date, daily_high_res_data)

    # Build response data
    data = {
        "state": "ok",
        "produced_kwh": produced,
        "consumed_total_kwh": consumed,
        "consumed_from_pv_kwh": consumed_self,
        "consumed_from_grid_kwh": consumed_grid,
        "consumed_from_pv_percent": consumed_self_rel,
        "consumed_from_grid_percent": consumed_grid_rel,
        "usage_fed_in_kwh": fed_in,
        "usage_self_consumed_kwh": used_on_site,
        "usage_fed_in_percent": usage_fed_in_rel,
        "usage_self_consumed_percent": usage_self_consumed_rel,
        "earned_feedin": earned,
        "earned_savings": saved,
        "earned_total": (earned+saved),
        "autarky": consumed_self_rel,
        "high_res": daily_high_res_data,
        "system": system,
        "battery_charged_kwh": ext["batt_charged"],
        "battery_discharged_kwh": ext["batt_discharged"],
    }
    return json.dumps(data)


# .../query?type=current
# .../query?type=dates
# .../query?type=historical&table=days&date=2022-08-03
# .../query?type=faults&limit=100   (raw fault/warning/status words + changes)
# etc.
@app.route("/query", methods=['GET'])
def handle_request():
    '''Answers all query requests.'''
    try:
        _type = request.args['type']
        logging.debug(f"Server: REST request of type '{_type}' received")

        if _type == "current":
            data = get_json_data_current()
            return data
        elif _type == "dates":
            data = get_json_data_dates()
            return data
        elif _type == "historical":
            table = request.args['table']
            _date = request.args['date']
            data = get_json_data_history(table, _date)
            return data
        elif _type == "real_time":
            hours = request.args['h']
            data = get_json_data_real_time(hours)
            return data
        elif _type == "days_in_month":
            _month = request.args['date']
            data = get_json_data_history_details("days", _month)
            return data
        elif _type == "months_in_year":
            _year = request.args['date']
            data = get_json_data_history_details("months", _year)
            return data
        elif _type == "years_in_all_time":
            data = get_json_data_history_details("years", "")
            return data
        elif _type == "faults":
            data = get_json_data_faults(request.args.get('limit', 100))
            return data
        elif _type == "statistics":
            data = get_json_data_statistics()
            return data

    except Exception:
        logging.exception("Error while handling HTTP request")
        data = {"state": "error"}
        return json.dumps(data)

@app.route("/name", methods=['GET'])
def handle_name():
    
    try:
        return json.dumps(config.config_data['sunalyzer']['name'])
        logging.debug(f"Server: REST request of type 'name' received")
    except Exception:
        logging.exception("Error while handling HTTP request")
        data = {"state": "error"}
        return json.dumps(data)


# Main loop
def main():
    '''Main loop.'''

    global config

    # Set up logging
    logging.basicConfig(
        filename='data/server.log', filemode='w',
        format='%(asctime)s %(levelname)-8s %(message)s',
        level=logging.INFO,
        datefmt='%Y-%m-%d %H:%M:%S')

    # Print version
    logging.info(f"Starting Sunalyzer server version {version.get_version()}")

    # Read the configuration from disk
    try:
        logging.info("Server: Reading backend configuration from config.yml")
        config = Config("data/config.yml")
    except Exception:
        exit()

    # Set log level
    logging.getLogger().setLevel(config.log_level)

    # Start the web server
    from waitress import serve
    serve(app,
          host=config.config_data['server']['ip'],
          port=config.config_data['server']['port'])

    # Exit
    logging.info("Server: Exiting main loop")
    logging.info("Server: Shutting down gracefully")


# Main entry point of the application
if __name__ == "__main__":
    main()
