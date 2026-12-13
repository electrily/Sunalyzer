import sqlite3

from grabber import db_is_initialised


def test_missing_file_is_not_initialised(tmp_path):
    assert not db_is_initialised(str(tmp_path / "db.sqlite"))


def test_empty_file_is_not_initialised(tmp_path):
    path = tmp_path / "db.sqlite"
    path.touch()
    assert not db_is_initialised(str(path))


def test_db_with_tables_is_initialised(tmp_path):
    path = tmp_path / "db.sqlite"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE all_time (date TEXT)")
    con.commit()
    con.close()
    assert db_is_initialised(str(path))
