#!/usr/bin/env python3
"""PostgreSQL aislado para las pruebas de equivalencia (pgserver, proceso de usuario, socket Unix).

Se ejecuta con el venv dedicado (.venv_pgtest), NUNCA con la base compartida:
  ./.venv_pgtest/bin/python src/evaluation/pg_equivalence/local_server.py start   # imprime el DSN
  ./.venv_pgtest/bin/python src/evaluation/pg_equivalence/local_server.py stop
Datos en .pgdata_xiyan_eq/ dentro del proyecto. Sin sudo, sin systemd y sin puerto TCP.
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PGDATA = ROOT / ".pgdata_xiyan_eq"
DBNAME = "xiyan_eq_local"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("start", "stop", "status"))
    a = p.parse_args()
    import pgserver
    if a.action == "start":
        srv = pgserver.get_server(str(PGDATA), cleanup_mode=None)
        if DBNAME not in srv.psql("SELECT datname FROM pg_database;"):
            srv.psql(f"CREATE DATABASE {DBNAME};")
        listen = srv.psql("SHOW listen_addresses;")
        print("listen_addresses:", " ".join(listen.split()))
        print(srv.get_uri(DBNAME))
    elif a.action == "stop":
        if PGDATA.exists():
            pgserver.get_server(str(PGDATA), cleanup_mode="stop").cleanup()
        print("detenido")
    else:
        print("datos:", PGDATA, "existe" if PGDATA.exists() else "no existe")


if __name__ == "__main__":
    sys.exit(main())
