"""Command line: python -m src.cli <command>.

  init-db                      create or migrate the database (TOWERSTATS_DB)
  import-sheet [--file F]      import the published sheet CSV (read-only), or a local CSV file
  rebuild                      recompute every derived table from the journal
  keys create | list | revoke K
  sign-test --url U --key K    send one signed snapshot (secret read without echo)
  compare [--csv F|URL]        CSV path vs SQLite path, on every compared output
  backup --dir D [--keep N]    consistent copy of the database, keeping the N most recent
"""

import argparse
import copy
import csv
import getpass
import io
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from typing import List, Optional

from . import db, parity, sheet_import, store
from .config import CSV_URL, normalize_game_mode
from .data_manager import SessionDataManager
from .derive import rebuild
from .signing import SIGNED_PATH, sign

TEST_VECTOR_BODY = os.path.join(db.BASE_PATH, "docs", "ingest-test-vector-body.json")
_KEY_RE = re.compile(r"^k(\d+)$")


def _connect(args):
    return db.connect(args.db)


def cmd_init_db(args) -> int:
    conn = _connect(args)
    print(f"Base prête : {db.db_path(args.db)} (schéma v{db.schema_version(conn)})")
    return 0


def cmd_import_sheet(args) -> int:
    conn = _connect(args)
    text = sheet_import.fetch_csv_text(url=args.url, path=args.file)
    result = sheet_import.import_csv_text(conn, text)
    print(
        f"Import n°{result['run']} : {result['rows_seen']} lignes, {result['stored']} nouvelles, "
        f"{result['duplicate']} déjà connues, {result['rejected']} refusées."
    )
    return 0


def cmd_rebuild(args) -> int:
    result = rebuild(_connect(args))
    print(f"Recalcul {result['rules_version']} : {result['rows']} lignes du jour, {result['sessions']} sessions.")
    return 0


def cmd_keys(args) -> int:
    conn = _connect(args)
    if args.action == "create":
        numbers = [int(m.group(1)) for (k,) in conn.execute("SELECT key_id FROM api_keys")
                   if (m := _KEY_RE.match(k))]
        key_id = f"k{max(numbers, default=0) + 1}"
        secret = secrets.token_hex(32)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("INSERT INTO api_keys (key_id, secret, created_at) VALUES (?, ?, ?)",
                     (key_id, secret, db.utc_minute()))
        conn.execute("COMMIT")
        print(f"Clé créée : {key_id}")
        print(f"Secret (affiché une seule fois, à copier dans ModFile/settings.json) : {secret}")
        return 0
    if args.action == "list":
        rows = conn.execute("SELECT key_id, created_at, last_used_at, revoked_at FROM api_keys ORDER BY created_at").fetchall()
        if not rows:
            print("Aucune clé.")
        for row in rows:
            state = f"révoquée le {row['revoked_at']}" if row["revoked_at"] else "active"
            print(f"{row['key_id']:<6} créée {row['created_at']}  dernière utilisation {row['last_used_at'] or '-'}  {state}")
        return 0
    if args.action == "revoke":
        if not args.key_id:
            print("Indique la clé à révoquer, par exemple : keys revoke k2", file=sys.stderr)
            return 2
        conn.execute("BEGIN IMMEDIATE")
        changed = conn.execute(
            "UPDATE api_keys SET revoked_at = ? WHERE key_id = ? AND revoked_at IS NULL",
            (db.utc_minute(), args.key_id),
        ).rowcount
        conn.execute("COMMIT")
        print(f"Clé {args.key_id} révoquée." if changed else f"Clé {args.key_id} inconnue ou déjà révoquée.")
        return 0 if changed else 1
    return 2


def cmd_sign_test(args) -> int:
    body = open(args.body or TEST_VECTOR_BODY, "rb").read()
    secret = os.environ.get("TOWERSTATS_TEST_SECRET") or getpass.getpass(f"Secret de {args.key} : ")
    timestamp = str(int(time.time()))
    nonce = secrets.token_hex(16)
    url = args.url.rstrip("/")
    if not url.endswith(SIGNED_PATH):
        url += SIGNED_PATH
    request = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json; charset=utf-8",
        "X-TS-Key": args.key,
        "X-TS-Timestamp": timestamp,
        "X-TS-Nonce": nonce,
        "X-TS-Signature": sign(secret, timestamp, nonce, body),
    })
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            status, text = response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        status, text = error.code, error.read().decode("utf-8", "replace")
    print(status, text)
    if not args.body:
        print("(Corps du vecteur de test, daté d'un autre jour : 422 « inconsistent » prouve que la signature est acceptée.)")
    return 0 if status < 500 else 1


def _csv_loader(source: str):
    if re.match(r"^https?://", source):
        text = sheet_import.fetch_csv_text(url=source)
    else:
        text = sheet_import.fetch_csv_text(path=source)
    manager = SessionDataManager()
    manager.load_rows(list(csv.DictReader(io.StringIO(text))))
    sessions = manager.get_sessions()
    return lambda: copy.deepcopy(sessions)


def ahead_session_keys(conn) -> set:
    """Sessions (group, day, mode) fed by a POST photo the sheet does not show yet."""
    keys = set()
    present = {r["content_hash"] for r in conn.execute("SELECT content_hash FROM sheet_presence")}
    for row in conn.execute(
        "SELECT s.value_raw, s.day, s.content_hash, s.source FROM day_rows d JOIN snapshots s ON s.seq = d.seq"
    ):
        if row["source"] == "sheet" or row["content_hash"] in present:
            continue
        session = {"date": row["day"], "data": json.loads(row["value_raw"])}
        SessionDataManager.normalize_session_players(session)
        group = SessionDataManager.calculate_session_id_from_players(session)
        mode = normalize_game_mode(session["data"].get("mode"))
        day = date.fromisoformat(row["day"])
        for offset in (0, 1):  # the midnight fix may file the evening under the next day
            keys.add((group, (day + timedelta(days=offset)).isoformat(), mode))
    return keys


def compare(csv_loader, sqlite_loader, now, ahead: set) -> dict:
    left = parity.site_outputs(csv_loader, now)
    right = parity.site_outputs(sqlite_loader, now)
    differing = sorted(name for name in set(left) | set(right) if left.get(name) != right.get(name))
    a_sessions = {(s.get("id"), s.get("date"), s.get("mode")): parity.canonical_json(s) for s in csv_loader()}
    b_sessions = {(s.get("id"), s.get("date"), s.get("mode")): parity.canonical_json(s) for s in sqlite_loader()}
    session_diffs = sorted(k for k in set(a_sessions) | set(b_sessions) if a_sessions.get(k) != b_sessions.get(k))
    explained = bool(session_diffs) and all(k in ahead for k in session_diffs)
    return {"differing_outputs": differing, "differing_sessions": session_diffs, "only_ahead": explained}


def cmd_compare(args) -> int:
    conn = _connect(args)
    csv_loader = _csv_loader(args.csv or CSV_URL)
    sqlite_loader = lambda: store.sqlite_sessions(conn)  # noqa: E731
    now = datetime.fromisoformat(args.now).replace(tzinfo=parity.PARIS) if args.now else parity.default_now(csv_loader())
    report = compare(csv_loader, sqlite_loader, now, ahead_session_keys(conn))
    if not report["differing_outputs"]:
        print(f"Identique : {len(parity.query_grid(csv_loader())) * 2 + 2} sorties comparées (maintenant = {now.isoformat()}).")
        return 0
    if report["only_ahead"]:
        print("Différences dues seulement à des photos POST que la feuille n'a pas encore :")
        for key in report["differing_sessions"]:
            print("  en avance :", " | ".join(key))
        return 0
    print(f"ÉCARTS : {len(report['differing_outputs'])} sorties différentes.")
    for key in report["differing_sessions"]:
        print("  session différente :", " | ".join(str(k) for k in key))
    for name in report["differing_outputs"][:20]:
        print("  sortie différente :", name)
    return 1


def cmd_backup(args) -> int:
    import glob
    import sqlite3

    os.makedirs(args.dir, exist_ok=True)
    target = os.path.join(args.dir, f"towerstats-{datetime.now().strftime('%Y%m%d-%H%M%S')}.db")
    source = _connect(args)
    dest = sqlite3.connect(target)
    with dest:
        source.backup(dest)
    dest.close()
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    copies = sorted(glob.glob(os.path.join(args.dir, "towerstats-*.db")))
    for old in copies[: max(0, len(copies) - args.keep)]:
        os.remove(old)
    print(f"Sauvegarde : {target} ({min(len(copies), args.keep)} copies gardées)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m src.cli", description="Outils towerstats")
    parser.add_argument("--db", help="chemin de la base (sinon TOWERSTATS_DB)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init-db").set_defaults(func=cmd_init_db)
    p = sub.add_parser("import-sheet")
    p.add_argument("--file", help="CSV local au lieu du CSV publié")
    p.add_argument("--url", help="autre URL de CSV publié")
    p.set_defaults(func=cmd_import_sheet)
    sub.add_parser("rebuild").set_defaults(func=cmd_rebuild)
    p = sub.add_parser("keys")
    p.add_argument("action", choices=["create", "list", "revoke"])
    p.add_argument("key_id", nargs="?")
    p.set_defaults(func=cmd_keys)
    p = sub.add_parser("sign-test")
    p.add_argument("--url", required=True, help="adresse du site, par exemple http://127.0.0.1:5000")
    p.add_argument("--key", required=True)
    p.add_argument("--body", help="fichier JSON à envoyer (par défaut : le vecteur de test)")
    p.set_defaults(func=cmd_sign_test)
    p = sub.add_parser("compare")
    p.add_argument("--csv", help="fichier CSV ou URL (par défaut : le CSV publié)")
    p.add_argument("--now", help="heure figée AAAA-MM-JJTHH:MM (Paris)")
    p.set_defaults(func=cmd_compare)
    p = sub.add_parser("backup")
    p.add_argument("--dir", required=True)
    p.add_argument("--keep", type=int, default=14)
    p.set_defaults(func=cmd_backup)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
