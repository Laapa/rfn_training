"""Маленькая база Tango для фейкового стенда: встроенная в PyTango (sqlite), с заплатками.

Запускает её fake_tango.py, отдельным процессом:  python stands/tango_db.py <папка> <порт>

У встроенной базы PyTango 9.5 есть баги, на которые программа не влияет и которые настоящий
стенд (там база MySQL) не имеет. Чиним их здесь, ничего не меняя в установленном пакете:
  1. при первом запуске схему таблиц ищет в текущей папке, не находит и виснет навсегда
     -> файл базы с таблицами создаём сами;
  2. в трёх запросах (поиск устройства по имени - именно им пользуется DeviceProxy) лишняя
     кавычка в начале SQL -> убираем её перед выполнением;
  3. опечатки в чтении свойств и перепутанные поля в ответе «где устройство?» -> свои версии;
  4. запись dserver/... зовёт несуществующий здесь Starter и виснет -> не зовём.
"""
import os
import sqlite3
import sys

import tango.databaseds
from tango.databaseds import database
from tango.databaseds.db_access import sqlite3 as db_sqlite


def create_db_file(path):
    here = os.getcwd()
    os.chdir(os.path.dirname(tango.databaseds.__file__))     # там лежит create_db_tables.sql
    try:
        statements = db_sqlite.get_create_db_statements()
    finally:
        os.chdir(here)
    if os.path.exists(path):
        os.remove(path)                                       # каждый запуск - чистая база
    conn = sqlite3.connect(path)
    try:
        for statement in statements:
            conn.execute(statement)
        conn.commit()
    finally:
        conn.close()


class FixedCursor:
    """Курсор sqlite, который убирает лишнюю кавычку в начале запроса."""
    def __init__(self, cursor):
        self._cursor = cursor

    def execute(self, sql, *args):
        if sql.startswith('"SELECT'):
            sql = sql[1:]
        return self._cursor.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._cursor, name)


@db_sqlite.use_cursor
def get_device_property(self, dev_name, properties):
    """Как в PyTango, но без опечатки (там result.append(attribute) вместо имени свойства)."""
    cursor = self.cursor
    result = [dev_name, str(len(properties))]
    for prop in properties:
        cursor.execute("SELECT count,value,name FROM property_device WHERE device = ? AND name LIKE ? "
                       "ORDER BY count", (dev_name, db_sqlite.replace_wildcard(prop)))
        rows = cursor.fetchall()
        result += [prop, str(len(rows))] + [row[1] for row in rows]
    return result


@db_sqlite.use_cursor
def get_class_property(self, class_name, properties):
    """Как в PyTango, но со списком result (там его забыли создать)."""
    cursor = self.cursor
    result = [class_name, str(len(properties))]
    for prop in properties:
        cursor.execute("SELECT count,value FROM property_class WHERE class=? AND name LIKE ? ORDER BY count",
                       (class_name, prop))
        rows = cursor.fetchall()
        result += [prop, str(len(rows))] + [row[1] for row in rows]
    return result


@db_sqlite.use_cursor
def import_device(self, dev_name):
    """Ответ на «где устройство?». В PyTango поля перепутаны (вместо адреса - версия).
    Порядок по протоколу Tango: имя, IOR, версия, сервер, хост, класс; числа: exported, pid."""
    cursor = self.cursor
    cursor.execute("SELECT exported,ior,version,pid,server,host,class FROM device WHERE name = ? COLLATE NOCASE",
                   (dev_name,))
    row = cursor.fetchone()
    if row is None:
        db_sqlite.th_exc(db_sqlite.DB_DeviceNotDefined, f"device {dev_name} not defined in the database !",
                         "DataBase::ImportDevice()")
    exported, ior, version, pid, server, host, klass = row
    return [int(exported or 0), int(pid or 0)], [dev_name, ior or "", str(version), server, host, klass]


def log_errors(cls):
    """Ошибки внутри базы PyTango глотает молча - печатаем их в лог (stands/run/tango_db.log)."""
    import functools
    import traceback

    def wrap(name, fn):
        @functools.wraps(fn)
        def inner(*args, **kwargs):
            try:
                result = fn(*args, **kwargs)
                if os.environ.get("FAKE_TANGO_TRACE"):
                    print(f"{name}{args[1:]} -> {result!r}"[:400], flush=True)
                return result
            except Exception:
                print(f"--- {name}{args[1:]}:\n{traceback.format_exc()}", flush=True)
                raise
        return inner

    for name, fn in list(vars(cls).items()):
        if callable(fn) and not name.startswith("_"):
            setattr(cls, name, wrap(name, fn))


def main():
    folder, port = sys.argv[1], sys.argv[2]
    os.makedirs(folder, exist_ok=True)
    os.chdir(folder)                                          # база ищет файл в текущей папке
    create_db_file("tango_database.db")
    original = db_sqlite.SqlDatabase.get_cursor
    db_sqlite.SqlDatabase.get_cursor = lambda self: FixedCursor(original(self))
    db_sqlite.SqlDatabase.get_device_property = get_device_property
    db_sqlite.SqlDatabase.get_class_property = get_class_property
    db_sqlite.SqlDatabase.import_device = import_device
    # при записи dserver/... база зовёт Starter (программу, что запускает серверы на стенде) - его
    # здесь нет, и запись виснет. Отключаем это оповещение.
    original_export = db_sqlite.SqlDatabase.export_device

    def export_device(self, *args, **kwargs):
        self.fire_to_starter = False
        return original_export(self, *args, **kwargs)
    db_sqlite.SqlDatabase.export_device = export_device
    log_errors(db_sqlite.SqlDatabase)
    database.main(["--port", port, "2"])


if __name__ == "__main__":
    main()
