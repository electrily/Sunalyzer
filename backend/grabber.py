import os
import time
import logging
import importlib
import signal
from os.path import exists
from datetime import date, datetime

# Project imports
from config import Config
from database import Database
import version


# Real time (24h) data
NUM_REAL_TIME_VALUES = 24*60  # 24h * 60 Minutes
real_time_seconds_counter = 0
config = None
run = True


# Helper function to insert new values into the DB
def insert_historical_values(
        db,
        table_name,
        date_string,
        produced,
        consumed,
        fed_in):
    '''Helper function to insert new values into the DB.'''
    query = f"SELECT * FROM {table_name} WHERE date='{date_string}'"
    rows = db.execute(query)

    if len(rows) == 0:
        # Create new row
        query = (f"INSERT INTO {table_name} VALUES ('{date_string}',"
                 f"{str(produced)}, {str(produced)}, "
                 f"{str(consumed)}, {str(consumed)}, "
                 f"{str(fed_in)}, {str(fed_in)})")
        db.execute(query)
    else:
        # Update existing row
        query = (f"UPDATE {table_name} SET "
                 f"produced_b = {str(produced)}, "
                 f"consumed_b = {str(consumed)}, "
                 f"fed_in_b = {str(fed_in)} WHERE date='{date_string}'")
        db.execute(query)


# Helper function to insert current values into the DB
def insert_current_values(
        db,
        produced,
        consumed_grid,
        consumed_pv,
        consumed_total,
        fed_in):
    '''Helper function to insert current values into the DB.'''
    rows = db.execute("SELECT * FROM current WHERE date='cur'")

    if len(rows) == 0:
        # Create day row
        query = (f"INSERT INTO current VALUES ('cur', "
                 f"{str(produced)}, {str(consumed_grid)}, "
                 f"{str(consumed_pv)}, {str(consumed_total)}, "
                 f"{str(fed_in)})")
        db.execute(query)
    else:
        # Update existing row
        query = (f"UPDATE current SET "
                 f"produced = {str(produced)}, "
                 f"consumed_grid = {str(consumed_grid)}, "
                 f"consumed_pv = {str(consumed_pv)}, "
                 f"consumed_total = {str(consumed_total)}, "
                 f"fed_in = {str(fed_in)} "
                 f"WHERE date='cur'")
        db.execute(query)


# Helper function to insert the high score values into the DB
def insert_high_scores(
        db,
        date_str,
        current_production_kw):
    '''Helper function to insert high score values into the DB.'''
    # Make sure table exists
    query = ("CREATE TABLE IF NOT EXISTS highscores "
             "(type STRING PRIMARY KEY, date STRING, value REAL)")
    db.execute(query)
    # Get current value
    query = "SELECT * FROM highscores WHERE type IS 'production'"
    rows = db.execute(query)
    if not rows:
        cur_high_score_value = 0.0
        query = ("INSERT INTO highscores (type,date,value) "
                 "VALUES('production','...',0.0);")
        db.execute(query)
    else:
        cur_high_score_value = rows[0][2]
    # Check if we have a high score
    if current_production_kw > cur_high_score_value:
        query = (f"UPDATE highscores SET "
                 f"value = {str(current_production_kw)}, "
                 f"date = '{date_str}' WHERE type IS 'production'")
        db.execute(query)


# Helper function to insert new values into the DB
def insert_real_time_values(db, time_string2, produced, consumed, fed_in):
    '''Helper function to insert new values into the DB.'''
    # Insert new data
    query = (f"INSERT INTO real_time (time, produced, consumed, fed_in) "
             f"VALUES('{time_string2}', {produced}, {consumed}, {fed_in})")
    db.execute(query)
    # Limit data
    query = (f"DELETE FROM real_time WHERE ID IN ("
             f"SELECT ID FROM real_time "
             f"ORDER BY ID DESC "
             f"LIMIT -1 OFFSET {NUM_REAL_TIME_VALUES})")
    db.execute(query)


# Helper function to insert high res values into the DB
def insert_high_res_values(
        db,
        day_string,
        time_string,
        produced,
        consumed,
        fed_in):
    '''Helper function to insert high res values into the DB.'''
    # Make sure table exists
    query = ("create table if not exists high_res "
             "(date STRING PRIMARY KEY, hrvalues STRING)")
    db.execute(query)

    # Get current entry
    query = (f"SELECT * FROM high_res WHERE date='{day_string}'")
    rows = db.execute(query)
    old_values = ""
    if not rows:
        # Create new row
        query = (f"INSERT INTO high_res (date,hrvalues) "
                 f"VALUES ('{day_string}', '');")
        db.execute(query)
    else:
        old_values = rows[0][1]

    # Append new values to old values
    new_value = (f"[\"{time_string}\","
                 f"{str(round(produced, 3))},"
                 f"{str(round(consumed, 3))},"
                 f"{str(round(fed_in, 3))}],")
    old_values += new_value

    # Update DB
    query = (f"UPDATE high_res SET "
             f"hrvalues = '{old_values}' "
             f"WHERE date='{day_string}'")
    db.execute(query)


# Extra per-period counters (grid import, battery charge/discharge) live in
# separate tables so the original tables and their column order stay as they
# are. Each value has an _a (first reading of the period) and _b (latest
# reading) column like the original tables; NULL when the device does not
# report it.
EXT_TABLES = {
    "days": "ext_days",
    "months": "ext_months",
    "years": "ext_years",
    "all_time": "ext_all_time",
}
EXT_VALUES = ("imported", "batt_charged", "batt_discharged")


def ensure_ext_tables(db):
    '''Creates the battery / grid import tables if missing (also in
    databases created by older Sunalyzer versions).'''
    columns = ", ".join(f"{v}_a REAL, {v}_b REAL" for v in EXT_VALUES)
    for name in EXT_TABLES.values():
        db.execute(f"CREATE TABLE IF NOT EXISTS {name} "
                   f"(date STRING PRIMARY KEY, {columns})")
    db.execute("CREATE TABLE IF NOT EXISTS battery_current "
               "(date STRING PRIMARY KEY, soc REAL, power_kw REAL)")
    db.execute("CREATE TABLE IF NOT EXISTS generator_current "
               "(date STRING PRIMARY KEY, power_kw REAL)")
    # Raw fault, warning and status words (decoded in a later step)
    db.execute("CREATE TABLE IF NOT EXISTS fault_words_current "
               "(name STRING PRIMARY KEY, kind STRING, value INTEGER, "
               "updated STRING)")
    db.execute("CREATE TABLE IF NOT EXISTS fault_word_changes "
               "(ID INTEGER PRIMARY KEY AUTOINCREMENT, time STRING, "
               "name STRING, kind STRING, old_value INTEGER, new_value INTEGER)")


def insert_ext_values(db, table_name, date_string, values):
    '''Inserts/updates the extra counters for one period.

    values: dict EXT_VALUES name -> lifetime counter (kWh) or None.
    The all_time row starts at 0 like the original all_time table.'''
    ext_table = EXT_TABLES[table_name]
    rows = db.execute(f"SELECT date FROM {ext_table} WHERE date=?",
                      (date_string,))
    if not rows:
        params = [date_string]
        for name in EXT_VALUES:
            value = values.get(name)
            start = 0.0 if (table_name == "all_time" and value is not None) \
                else value
            params += [start, value]
        placeholders = ", ".join("?" * len(params))
        db.execute(f"INSERT INTO {ext_table} VALUES ({placeholders})", params)
    else:
        # COALESCE fills _a once a value becomes available mid-period.
        sets = ", ".join(f"{v}_a = COALESCE({v}_a, ?), {v}_b = ?"
                         for v in EXT_VALUES)
        params = []
        for name in EXT_VALUES:
            value = values.get(name)
            start = 0.0 if (table_name == "all_time" and value is not None) \
                else value
            params += [start, value]
        db.execute(f"UPDATE {ext_table} SET {sets} WHERE date=?",
                   params + [date_string])


def insert_battery_minute(db, day_string, time_string, soc, power_kw):
    '''Stores the per-minute battery values for the 24h and day charts.

    battery_real_time mirrors real_time (one row per minute, last 24 h);
    battery_high_res mirrors high_res (one JSON-ish list per day).'''
    db.execute("CREATE TABLE IF NOT EXISTS battery_real_time "
               "(ID INTEGER PRIMARY KEY AUTOINCREMENT, time STRING, "
               "power_kw REAL, soc REAL)")
    db.execute("INSERT INTO battery_real_time (time, power_kw, soc) "
               "VALUES (?, ?, ?)", (time_string, power_kw, soc))
    db.execute(f"DELETE FROM battery_real_time WHERE ID IN ("
               f"SELECT ID FROM battery_real_time ORDER BY ID DESC "
               f"LIMIT -1 OFFSET {NUM_REAL_TIME_VALUES})")

    db.execute("CREATE TABLE IF NOT EXISTS battery_high_res "
               "(date STRING PRIMARY KEY, hrvalues STRING)")
    entry = (f"[\"{time_string}\",{round(power_kw or 0.0, 3)},"
             f"{round(soc or 0.0, 1)}],")
    rows = db.execute("SELECT hrvalues FROM battery_high_res WHERE date=?",
                      (day_string,))
    if rows:
        db.execute("UPDATE battery_high_res SET hrvalues=? WHERE date=?",
                   (rows[0][0] + entry, day_string))
    else:
        db.execute("INSERT INTO battery_high_res VALUES (?, ?)",
                   (day_string, entry))


# Fault word changes kept in the log (oldest removed first)
MAX_FAULT_WORD_CHANGES = 10000


def insert_fault_words(db, words, timestamp):
    '''Stores the latest raw fault words and logs every change.

    words: {name: {'kind': 'state'|'warning'|'fault', 'value': int}}.
    The first value seen for a word is logged too (old_value NULL), so the
    log always starts from a known state.'''
    for name, word in words.items():
        rows = db.execute("SELECT value FROM fault_words_current WHERE name=?",
                          (name,))
        old = rows[0][0] if rows else None
        if old != word['value']:
            db.execute("INSERT INTO fault_word_changes "
                       "(time, name, kind, old_value, new_value) "
                       "VALUES (?, ?, ?, ?, ?)",
                       (timestamp, name, word['kind'], old, word['value']))
            if old is not None:
                logging.info(f"Grabber: {word['kind']} word '{name}' changed "
                             f"0x{old:04X} -> 0x{word['value']:04X}")
        db.execute("INSERT OR REPLACE INTO fault_words_current "
                   "VALUES (?, ?, ?, ?)",
                   (name, word['kind'], word['value'], timestamp))
    db.execute(f"DELETE FROM fault_word_changes WHERE ID IN ("
               f"SELECT ID FROM fault_word_changes ORDER BY ID DESC "
               f"LIMIT -1 OFFSET {MAX_FAULT_WORD_CHANGES})")


def insert_battery_current(db, soc, power_kw):
    '''Stores the latest battery state (single row).'''
    db.execute("INSERT OR REPLACE INTO battery_current VALUES ('cur', ?, ?)",
               (soc, power_kw))


# Helper function to check whether the DB holds Sunalyzer's tables
def db_is_initialised(file_name):
    '''True if the DB file exists and contains the all_time table.

    The web server opens the DB on every request, which creates an empty
    file when the grabber has not run successfully yet. Checking for the
    file alone would then skip table creation.'''
    if not exists(file_name):
        return False
    db = Database(file_name)
    rows = db.execute("SELECT name FROM sqlite_master "
                      "WHERE type='table' AND name='all_time'")
    return len(rows) > 0


# Helper function to create a new DB
def create_new_db():
    '''Helper function to create a new DB.'''
    new_db = Database("data/db.sqlite")

    # Historical data tables
    table_names = ["days", "months", "years", "all_time"]
    for name in table_names:
        query = (f"create table if not exists {name} ("
                 "date STRING PRIMARY KEY,"
                 "produced_a REAL, produced_b REAL,"
                 "consumed_a REAL, consumed_b REAL,"
                 "fed_in_a REAL, fed_in_b REAL)")
        new_db.execute(query)

    # Add initial all time row
    query = ("INSERT INTO all_time VALUES ('all_time',0,0,0,0,0,0)")
    new_db.execute(query)

    # Current data table
    query = ("create table if not exists current"
             "(date STRING PRIMARY KEY, "
             "produced REAL, consumed_grid REAL, consumed_pv REAL, "
             "consumed_total REAL, fed_in REAL)")
    new_db.execute(query)

    # Real time data table
    query = ("create table if not exists real_time"
             "(ID INTEGER PRIMARY KEY AUTOINCREMENT, "
             "time STRING, produced REAL, consumed REAL, fed_in REAL)")
    new_db.execute(query)
    # Insert null data
    for x in range(NUM_REAL_TIME_VALUES):  # 24h * 60 minutes
        query = (f"INSERT INTO real_time VALUES"
                 f"('{str(x)}', '...', '0.0', '0.0', '0.0')")
        new_db.execute(query)

    # Add highscores
    query = ("CREATE TABLE IF NOT EXISTS highscores "
             "(type STRING PRIMARY KEY, date STRING, value REAL)")
    new_db.execute(query)
    query = ("INSERT INTO highscores (type,date,value) "
             "VALUES('production','...',0.0);")
    new_db.execute(query)

    # Add high res data table
    query = ("CREATE TABLE IF NOT EXISTS high_res "
             "(date STRING PRIMARY KEY, hrvalues STRING)")
    new_db.execute(query)


# Loads the device class with the given name
def load_device_plugin(device_name):
    '''Loads the device class with the given name.'''
    module = importlib.import_module("devices." + device_name)
    class_ = getattr(module, device_name)
    device = class_(config)
    return device


# Sets the time zone environment variable
def set_time_zone(tz):
    '''Sets the time zone environment variable.'''
    if tz is None:
        logging.warn("Grabber: Warning: No time zone set")
    else:
        logging.info(f"Grabber: Setting tme zone to {tz}")
        os.environ['TZ'] = tz
        time.tzset()
        logging.info(f"Grabber: Time is now {time.strftime('%X %x %Z')}")


# Updates data in the data base
def update_data(device):
    '''Updates data in the data base.'''
    global real_time_seconds_counter

    # Download new data from the actual PV device
    device.update()

    # Open connection to data base
    db = Database("data/db.sqlite")

    # Time strings
    year_string = date.today().strftime("%Y")
    month_string = year_string + "-" + date.today().strftime("%m")
    day_string = month_string + "-" + date.today().strftime("%d")

    # Capture daily data
    insert_historical_values(
        db,
        "days",
        day_string,
        device.total_energy_produced_kwh,
        device.total_energy_consumed_kwh,
        device.total_energy_fed_in_kwh)

    # Capture monthly data
    insert_historical_values(
        db,
        "months", month_string,
        device.total_energy_produced_kwh,
        device.total_energy_consumed_kwh,
        device.total_energy_fed_in_kwh)

    # Capture yearly data
    insert_historical_values(
        db,
        "years",
        year_string,
        device.total_energy_produced_kwh,
        device.total_energy_consumed_kwh,
        device.total_energy_fed_in_kwh)

    # Capture all time data
    insert_historical_values(
        db,
        "all_time",
        "all_time",
        device.total_energy_produced_kwh,
        device.total_energy_consumed_kwh,
        device.total_energy_fed_in_kwh)

    # Capture grid import and battery counters (if the device reports them)
    ext_values = {
        "imported": getattr(device, "total_energy_imported_kwh", None),
        "batt_charged": getattr(device, "total_energy_battery_charged_kwh", None),
        "batt_discharged": getattr(device, "total_energy_battery_discharged_kwh", None),
    }
    for table_name, date_value in (("days", day_string),
                                   ("months", month_string),
                                   ("years", year_string),
                                   ("all_time", "all_time")):
        insert_ext_values(db, table_name, date_value, ext_values)
    if getattr(device, "has_battery", False):
        insert_battery_current(db, device.battery_soc_percent,
                               device.current_power_battery_kw)
    fault_words = getattr(device, "fault_words", None)
    if fault_words:
        insert_fault_words(db, fault_words,
                           datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    if getattr(device, "current_power_generator_kw", None) is not None:
        db.execute("INSERT OR REPLACE INTO generator_current VALUES ('cur', ?)",
                   (device.current_power_generator_kw,))

    # Store the current values
    insert_current_values(
        db,
        device.current_power_produced_kw,
        device.current_power_consumed_from_grid_kw,
        device.current_power_consumed_from_pv_kw,
        device.current_power_consumed_total_kw,
        device.current_power_fed_in_kw)

    # Store the high scores
    insert_high_scores(db, day_string, device.current_power_produced_kw)

    # Store the real time data
    real_time_seconds_counter = real_time_seconds_counter - \
        config.config_data['grabber']['interval_s']
    if real_time_seconds_counter <= 0:
        # Time string
        time_string = datetime.now().strftime("%H:%M")
        # Store in data base
        # One summary line per minute, also at normal log level, so the log
        # shows the grabber is alive and what it is reading.
        logging.info(
            f"Grabber: {time_string} "
            f"PV {device.current_power_produced_kw:.2f} kW | "
            f"load {device.current_power_consumed_total_kw:.2f} kW | "
            f"grid in {device.current_power_consumed_from_grid_kw:.2f} kW | "
            f"fed in {device.current_power_fed_in_kw:.2f} kW"
            + (f" | battery {device.battery_soc_percent:.0f} % "
               f"{device.current_power_battery_kw:+.2f} kW"
               if getattr(device, "has_battery", False)
               and device.battery_soc_percent is not None
               and device.current_power_battery_kw is not None else ""))

        insert_real_time_values(
            db,
            time_string,
            device.current_power_produced_kw,
            device.current_power_consumed_total_kw,
            device.current_power_fed_in_kw)

        insert_high_res_values(
            db,
            day_string,
            time_string,
            device.current_power_produced_kw,
            device.current_power_consumed_total_kw,
            device.current_power_fed_in_kw)

        if (getattr(device, "has_battery", False)
                and device.current_power_battery_kw is not None):
            insert_battery_minute(db, day_string, time_string,
                                  device.battery_soc_percent,
                                  device.current_power_battery_kw)

        real_time_seconds_counter = 60  # Reset counter to one minute


# This is called when SIGTERM is received
def handler_stop_signals(signum, frame):
    global run
    logging.debug("Grabber: SIGTERM/SIGINT received")
    run = False


# Main loop
def main():
    '''Main loop.'''
    global config

    # Set up signal handlers
    signal.signal(signal.SIGINT, handler_stop_signals)
    signal.signal(signal.SIGTERM, handler_stop_signals)

    # Set up logging
    logging.basicConfig(
        filename='data/grabber.log', filemode='w',
        format='%(asctime)s %(levelname)-8s %(message)s',
        level=logging.INFO,
        datefmt='%Y-%m-%d %H:%M:%S')

    # Print version
    logging.info(f"Starting Sunalyzer grabber version {version.get_version()}")

    # Read the configuration from disk
    try:
        logging.info("Grabber: Reading backend configuration from config.yml")
        config = Config("data/config.yml")
    except Exception:
        exit()

    # Set log level
    logging.getLogger().setLevel(config.log_level)

    # Set time zone
    set_time_zone(config.config_data.get("time_zone"))

    # Dynamically load the device
    try:
        device_name = config.config_data['device']['type']
        logging.info(f"Grabber: Loading device adapter '{device_name}'")
        device = load_device_plugin(device_name)
    except Exception:
        logging.exception("creating the device adapter failed")
        exit()

    # Prepare the data base
    logging.info("Grabber: Checking if data base exists")
    if not db_is_initialised("data/db.sqlite"):
        logging.info("Grabber: Data base does not exist. Creating new one")
        create_new_db()
    ensure_ext_tables(Database("data/db.sqlite"))

    # Grabber main loop
    logging.debug("Grabber: Entering main loop")
    while run:
        if logging.getLogger().level == logging.DEBUG:
            time_string = datetime.now().strftime("%H:%M")
            logging.debug(f"Grabber: {time_string}: Updating device data")

        try:
            update_data(device)
        except Exception:
            logging.exception("Updating data from device failed")

        time.sleep(config.config_data['grabber']['interval_s'])

    # Exit
    logging.info("Grabber: Exiting main loop")
    logging.info("Grabber: Shutting down gracefully")


# Main entry point of the application
if __name__ == "__main__":
    main()
