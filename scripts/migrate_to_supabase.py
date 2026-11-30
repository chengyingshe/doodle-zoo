#!/usr/bin/env python3
"""Migrate the doodle-zoo Blob JSON backup into Supabase Postgres.

Reads ~/workspace/doodle-zoo-deploy/data/zoo-backup-2026-11-30.json, runs the
schema DDL, then inserts every row. Skips the 'migration-probe' device, which
was created by a diagnostic probe, not a real visitor. Prints row counts
before and after; nothing secret is printed.

Usage: migrate_to_supabase.py <supabase-project-ref>
"""
import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

BASE = "https://api.supabase.com/v1"
CONNECTION = "custom.supabase"
ALLOWED_HOSTS = ["api.supabase.com"]
BACKUP = os.path.expanduser(
    "~/workspace/doodle-zoo-deploy/data/zoo-backup-2026-11-30.json")
SCHEMA = os.path.expanduser(
    "~/workspace/doodle-zoo-deploy/supabase/schema.sql")
SKIP_DEVICES = {"migration-probe"}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def sql_query(ref, sql, read_only=False):
    body = json.dumps({"query": sql, "read_only": read_only}).encode()
    req = urllib.request.Request(f"{BASE}/projects/{ref}/database/query",
                                 data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    add_surrogate_to_request(req, CONNECTION, allowed_hosts=ALLOWED_HOSTS)
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=120) as resp:
            return resp.status, read_json_response(resp)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")[:2000]


def lit(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, str):
        return "'" + v.replace("'", "''") + "'"
    if isinstance(v, list):
        if not v:
            return "'{}'"
        return "ARRAY[" + ", ".join(lit(x) for x in v) + "]"
    if isinstance(v, dict):
        return "'" + json.dumps(v, ensure_ascii=False).replace("'", "''") + "'::jsonb"
    raise TypeError(f"cannot literalize {type(v)}")


def rows(table, cols, values):
    if not values:
        print(f"{table}: 0 rows to insert, skipped")
        return ""
    col_list = ", ".join(cols)
    val_list = ",\n  ".join("(" + ", ".join(lit(v) for v in row) + ")" for row in values)
    return f"insert into public.{table} ({col_list}) values\n  {val_list};"


def main(argv):
    ref = argv[0]
    db = json.load(open(BACKUP))

    print("== creating schema ==")
    status, out = sql_query(ref, open(SCHEMA).read())
    print("schema status:", status, str(out)[:300])

    stmts = []
    stmts.append(rows("meta", ["id", "next_id", "next_custom_id"],
                      [(1, db["nextId"], db["nextCustomId"])]))
    animal_cols = ["id", "name", "species", "species_label", "habitat",
                   "image_url", "artist_name", "device_id", "score", "verdict",
                   "comment", "suggestion", "special_approval", "created_at",
                   "last_fed_at", "satiety_updated_at", "satiety", "affection",
                   "level", "feed_count", "play_count", "rating_avg",
                   "rating_count", "ratings", "is_custom", "custom_kind",
                   "custom_description", "custom_foods", "custom_species_id"]
    animal_vals = []
    for a in db["animals"]:
        animal_vals.append((
            a["id"], a["name"], a["species"], a["speciesLabel"], a["habitat"],
            a["imageUrl"], a.get("artistName", "访客"), a.get("deviceId"),
            a["score"], a.get("verdict", ""), a.get("comment", ""),
            a.get("suggestion", ""), a.get("specialApproval", False),
            a["createdAt"], a["lastFedAt"], a.get("satietyUpdatedAt"),
            a.get("satiety"), a.get("affection", 0), a.get("level", 1),
            a.get("feedCount", 0), a.get("playCount", 0),
            a.get("ratingAvg"), a.get("ratingCount", 0),
            a.get("ratings", {}), a.get("isCustom", False),
            a.get("customKind"), a.get("customDescription"),
            a.get("customFoods"), a.get("customSpeciesId")))
    stmts.append(rows("animals", animal_cols, animal_vals))

    cs_cols = ["id", "label", "description", "kind", "habitat", "foods",
               "friendly_with", "created_by", "created_at"]
    cs_vals = [(c["id"], c["label"], c.get("description", ""), c["kind"],
                c["habitat"], c.get("foods", []), c.get("friendlyWith", []),
                c.get("createdBy", ""), c["createdAt"])
               for c in db.get("customSpecies", [])]
    stmts.append(rows("custom_species", cs_cols, cs_vals))

    kb_vals = [(k["nickname"], k["points"], k["week"])
               for k in db.get("keeperBoard", [])]
    stmts.append(rows("keeper_board", ["nickname", "points", "week"], kb_vals))

    dev_cols = ["device_id", "inventory", "feed_count", "rate_count",
                "five_star_count", "pick_count", "play_count", "soothe_count",
                "keeper_points", "achievements", "tasks_date", "tasks",
                "tasks_claimed"]
    dev_vals = []
    for did, d in db.get("devices", {}).items():
        if did in SKIP_DEVICES:
            print(f"skipping probe device {did}")
            continue
        dev_vals.append((
            did, d.get("inventory", {}), d.get("feedCount", 0),
            d.get("rateCount", 0), d.get("fiveStarCount", 0),
            d.get("pickCount", 0), d.get("playCount", 0),
            d.get("sootheCount", 0), d.get("keeperPoints", 0),
            d.get("achievements", []), d.get("tasksDate", ""),
            d.get("tasks", {}), d.get("tasksClaimed", [])))
    stmts.append(rows("devices", dev_cols, dev_vals))

    tree_vals = [(tid, t["apples"], t["updatedAt"])
                 for tid, t in db.get("trees", {}).items()]
    stmts.append(rows("trees", ["id", "apples", "updated_at"], tree_vals))

    src_vals = [(sid, s["stock"], s["updatedAt"])
                for sid, s in db.get("sources", {}).items()]
    stmts.append(rows("sources", ["id", "stock", "updated_at"], src_vals))

    print("== inserting data ==")
    for s in stmts:
        if not s:
            continue
        table = s.split("(")[0].split()[-1]
        status, out = sql_query(ref, s)
        print(f"{table}: status {status} {str(out)[:200]}")
        if status >= 300:
            return 1

    print("== verifying counts ==")
    status, out = sql_query(ref,
        "select (select count(*) from public.animals) as animals,"
        " (select count(*) from public.custom_species) as custom_species,"
        " (select count(*) from public.keeper_board) as keeper_board,"
        " (select count(*) from public.devices) as devices,"
        " (select count(*) from public.trees) as trees,"
        " (select count(*) from public.sources) as sources,"
        " (select next_id from public.meta where id = 1) as next_id;",
        read_only=True)
    print("counts:", json.dumps(out, ensure_ascii=False))
    return 0 if status < 300 else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
