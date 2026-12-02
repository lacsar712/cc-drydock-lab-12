"""drydock-12 主能力：临界测厚伴生缺陷闸。

工程形态（伴生取舍已落定）——主能力「临界测厚伴生缺陷闸」取**缺陷建档**边：

* 临界样条入账同刻，在一个写事务内落三件主轨数据：
  1. ``thickness_readings`` 临界样条（亮灯事实）；
  2. ``dd12_crit_gate_snapshots`` 坞检快照表：闸键 ``gate_key`` 唯一，
     同一闸键二次回刷一律拒绝（``GateKeyRejected``，拒回刷）；
  3. ``defect_grades`` 伴生缺陷正式行（被选边=缺陷建档，分级详情只跟它）。
* 双写两轨的旁轨：``dd12_crit_shadow_ledger`` 适航旁路账册（边表），
  记录临界预警**指纹**集；看板改读该指纹集。仅灯无行时指纹 ``reconciled=0``，
  对账不得把影子当成已建档绿（失败测乙）。
* 并发：进程内 ``_WRITE_LOCK`` + SQLite ``BEGIN IMMEDIATE`` + 闸键/指纹唯一约束，
  双席（测厚入账 / 分级建档）同刻收敛到同一快照、同一指纹、唯一正式伴生缺陷，
  预警指纹不被互盖。

骨签：drydock-12-临界测厚伴生缺陷闸
尾签：drydock-12
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

import db
from db import execute, fetch_all, fetch_one

BONE_SIGNATURE = "drydock-12-临界测厚伴生缺陷闸"
TAIL_SIGNATURE = "drydock-12"
CUT_ID = "dd-f12"

STATE_COMPANION = "伴生已建档"
STATE_LAMP_ONLY = "仅灯无行"

LEDGER_KIND = "适航旁路账册"
SHADOW_KIND_WARNING = "临界预警指纹"
SHADOW_KIND_LAMP_ONLY = "仅灯无行影"

RACE_GATE_KEY = "race_dd_crit_def_12"
RACE_ZONE = "C-RACE-DD12"
RACE_SIDE = "左舷"
RACE_READING_MM = 9.7
RACE_MIN_ALLOW_MM = 10.0

YH18_IMO = "9456677"

# 进程内双席写串行化；跨进程由 BEGIN IMMEDIATE + 唯一约束兜底。
_WRITE_LOCK = threading.RLock()
_SCHEMA_READY = False


class GateError(ValueError):
    """伴生闸业务拒绝。"""


class GateKeyRejected(GateError):
    """闸键已写入坞检快照表，拒绝回刷。"""


def _now() -> str:
    return datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")


def _slug(text: str) -> str:
    keep = []
    for ch in str(text):
        if ch.isalnum() or ch in ("-", "_"):
            keep.append(ch)
        else:
            keep.append("-")
    return "".join(keep).strip("-")[:48] or "sample"


def _ensure_schema() -> None:
    global _SCHEMA_READY
    if not _SCHEMA_READY:
        db.init_schema()
        _SCHEMA_READY = True


@contextmanager
def gate_tx() -> Iterator[sqlite3.Connection]:
    """显式立即写事务，缩短争用窗口并保证闸键检查/插入原子。"""
    _ensure_schema()
    db.ensure_data_dir()
    conn = sqlite3.connect(str(db.DB_PATH), timeout=15.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 15000")
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()


def fingerprint_for(gate_key: str, window: dict[str, Any]) -> str:
    """预警旁路指纹：骨签 + 闸键 + 样条同窗值的稳定哈希。"""
    canonical = json.dumps(window, ensure_ascii=False, sort_keys=True, default=str)
    digest = hashlib.sha256(
        f"{BONE_SIGNATURE}|{CUT_ID}|{gate_key}|{canonical}".encode("utf-8")
    ).hexdigest()[:16].upper()
    return f"FP12-{digest}"


def derive_gate_key(ship_id: int, zone_code: str, taken_at: str | None,
                   supplied: str | None = None) -> str:
    if supplied:
        return str(supplied)
    stamp = (taken_at or _now()).replace("-", "").replace(":", "").replace(" ", "-")
    return f"dd12-crit-s{int(ship_id)}-{_slug(zone_code)}-{stamp}-{uuid.uuid4().hex[:6]}"


def build_sample_window(*, ship_id: int, zone_code: str, plate_side: str,
                        reading_mm: float, min_allow_mm: float, verdict: str,
                        taken_at: str, gauge_serial: str = "",
                        measured_by: str = "", reading_id: int | None = None) -> dict[str, Any]:
    return {
        "cut_id": CUT_ID,
        "bone_signature": BONE_SIGNATURE,
        "ship_id": int(ship_id),
        "reading_id": reading_id,
        "zone_code": zone_code,
        "plate_side": plate_side,
        "reading_mm": float(reading_mm),
        "min_allow_mm": float(min_allow_mm),
        "verdict": verdict,
        "taken_at": taken_at,
        "gauge_serial": gauge_serial or "",
        "measured_by": measured_by or "",
    }


def _ship_name(conn: sqlite3.Connection, ship_id: int) -> str:
    row = fetch_one(conn, "SELECT ship_name FROM ships WHERE id = ?", (int(ship_id),))
    return (row or {}).get("ship_name", f"ship#{ship_id}")


def _companion_dict(conn: sqlite3.Connection, defect_id: int | None) -> dict[str, Any] | None:
    if not defect_id:
        return None
    return fetch_one(conn, "SELECT * FROM defect_grades WHERE id = ?", (int(defect_id),))


def _shadow_dict(conn: sqlite3.Connection, gate_key: str) -> dict[str, Any] | None:
    return fetch_one(
        conn,
        "SELECT * FROM dd12_crit_shadow_ledger WHERE gate_key = ?",
        (gate_key,),
    )


def _card_from_snapshot(snap: dict[str, Any], conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    own_conn = conn is None
    if own_conn:
        cm = db.connect()
        conn = cm.__enter__()
    try:
        ship = fetch_one(conn, "SELECT ship_name, imo_code FROM ships WHERE id = ?",
                         (snap["ship_id"],))
        companion = _companion_dict(conn, snap.get("companion_defect_id"))
        shadow = _shadow_dict(conn, snap["gate_key"])
    finally:
        if own_conn:
            conn.commit()
            cm.__exit__(None, None, None)

    try:
        sample = json.loads(snap.get("sample_window_json") or "{}")
    except json.JSONDecodeError:
        sample = {}
    # 以快照列兜底，保证同窗字段齐全。
    sample.update({
        "zone_code": snap["zone_code"],
        "plate_side": snap["plate_side"],
        "reading_mm": snap["reading_mm"],
        "min_allow_mm": snap["min_allow_mm"],
        "verdict": snap["verdict"],
    })
    green = (
        snap["gate_state"] == STATE_COMPANION
        and companion is not None
        and shadow is not None
        and int(shadow.get("reconciled") or 0) == 1
    )
    return {
        "gate_key": snap["gate_key"],
        "cut_id": snap.get("cut_id", CUT_ID),
        "bone_signature": snap.get("bone_signature", BONE_SIGNATURE),
        "ship_id": snap["ship_id"],
        "ship_name": (ship or {}).get("ship_name"),
        "imo_code": (ship or {}).get("imo_code"),
        "reading_id": snap.get("reading_id"),
        "sample": sample,
        "sample_window_json": snap.get("sample_window_json"),
        "fingerprint": snap["fingerprint"],
        "gate_state": snap["gate_state"],
        "green": bool(green),
        "companion": companion,
        "shadow": shadow,
        "reconciled": bool(shadow and int(shadow.get("reconciled") or 0) == 1),
        "flush_count": int(snap.get("flush_count") or 1),
        "created_at": snap.get("created_at"),
        "updated_at": snap.get("updated_at"),
    }


def gate_card(*, gate_key: str | None = None, reading_id: int | None = None) -> dict[str, Any] | None:
    """读取单张闸卡（样条值与缺陷详情同窗）。"""
    _ensure_schema()
    with db.connect() as conn:
        if gate_key is not None:
            snap = fetch_one(conn,
                             "SELECT * FROM dd12_crit_gate_snapshots WHERE gate_key = ?",
                             (str(gate_key),))
        elif reading_id is not None:
            snap = fetch_one(conn,
                             "SELECT * FROM dd12_crit_gate_snapshots WHERE reading_id = ?",
                             (int(reading_id),))
        else:
            raise GateError("gate_card 需要 gate_key 或 reading_id")
        if not snap:
            return None
        return _card_from_snapshot(snap, conn)


def list_gate_cards(ship_id: int | None = None, breach_only: bool = False) -> list[dict[str, Any]]:
    _ensure_schema()
    with db.connect() as conn:
        sql = "SELECT * FROM dd12_crit_gate_snapshots"
        params: tuple = ()
        if ship_id:
            sql += " WHERE ship_id = ?"
            params = (int(ship_id),)
        sql += " ORDER BY id DESC"
        snaps = fetch_all(conn, sql, params)
        cards = [_card_from_snapshot(s, conn) for s in snaps]
    if breach_only:
        cards = [c for c in cards if not c["green"]]
    return cards


def fingerprint_board(ship_id: int | None = None,
                       unreconciled_only: bool = False) -> list[dict[str, Any]]:
    """看板改读的「预警旁路指纹集」（适航旁路账册边表）。"""
    _ensure_schema()
    sql = """
        SELECT l.*, s.ship_name, s.imo_code,
               g.zone_code AS gate_zone, g.plate_side AS gate_side,
               g.verdict AS gate_verdict, g.gate_state AS gate_state
        FROM dd12_crit_shadow_ledger l
        JOIN ships s ON s.id = l.ship_id
        LEFT JOIN dd12_crit_gate_snapshots g ON g.gate_key = l.gate_key
    """
    where = []
    params: list[Any] = []
    if ship_id:
        where.append("l.ship_id = ?")
        params.append(int(ship_id))
    if unreconciled_only:
        where.append("l.reconciled = 0")
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY l.id DESC"
    with db.connect() as conn:
        return fetch_all(conn, sql, tuple(params))


def reconcile_companions() -> dict[str, Any]:
    """边表（旁路账册指纹）↔ 主表（defect_grades 正式伴生集合）伴生对账。

    口径：影子指纹永远不等于已建档；只有快照指针指向且 defect_grades 中
    真实存在、且 linked_reading_id 对得上的正式缺陷才算配对。
    """
    _ensure_schema()
    now = _now()
    breach_keys: list[str] = []
    paired_keys: list[str] = []
    breach_cards: list[dict[str, Any]] = []
    with db.connect() as conn:
        snaps = fetch_all(conn, "SELECT * FROM dd12_crit_gate_snapshots ORDER BY id")
        for snap in snaps:
            key = snap["gate_key"]
            did = snap.get("companion_defect_id")
            defect = _companion_dict(conn, did) if did else None
            linked_ok = bool(
                defect
                and (
                    defect.get("linked_reading_id") is None
                    or snap.get("reading_id") is None
                    or int(defect["linked_reading_id"]) == int(snap["reading_id"])
                )
            )
            if snap["gate_state"] == STATE_COMPANION and linked_ok:
                paired_keys.append(key)
            else:
                breach_keys.append(key)
                card = _card_from_snapshot(snap, conn)
                breach_cards.append(card)

        shadows = fetch_all(conn, "SELECT * FROM dd12_crit_shadow_ledger ORDER BY id")
        unreconciled_keys = [
            row["gate_key"] for row in shadows if int(row.get("reconciled") or 0) == 0
        ]
        fingerprint_count = len(shadows)

    all_breach_keys = sorted(set(breach_keys) | set(unreconciled_keys))
    return {
        "cut_id": CUT_ID,
        "bone_signature": BONE_SIGNATURE,
        "tail_signature": TAIL_SIGNATURE,
        "reconciled_at": now,
        "checked": len(snaps),
        "paired": len(paired_keys),
        "paired_keys": paired_keys,
        "breach_count": len(all_breach_keys),
        "breach_keys": all_breach_keys,
        "breaches": breach_cards,
        "fingerprint_count": fingerprint_count,
        "unreconciled_fingerprint_keys": sorted(set(unreconciled_keys)),
        "ok": not all_breach_keys,
        "note": "边表指纹仅为预警旁影；配对只认 defect_grades 正式伴生行",
    }


def _insert_reading(conn: sqlite3.Connection, payload: dict[str, Any], now: str,
                    verdict: str) -> int:
    return execute(
        conn,
        """
        INSERT INTO thickness_readings
        (ship_id, zone_code, plate_side, reading_mm, min_allow_mm, gauge_serial,
         taken_at, measured_by, verdict)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            int(payload["ship_id"]),
            payload["zone_code"],
            payload["plate_side"],
            float(payload["reading_mm"]),
            float(payload["min_allow_mm"]),
            payload.get("gauge_serial", ""),
            payload.get("taken_at", now),
            payload.get("measured_by", "dispatcher"),
            verdict,
        ),
    )


def record_critical_with_companion(payload: dict[str, Any], actor: str,
                                   verdict: str | None = None) -> dict[str, Any]:
    """主轨：临界样条入账 + 闸键快照 + 正式伴生缺陷 + 旁路指纹，单事务双写两轨。

    同一 gate_key 二次回刷抛 GateKeyRejected（拒回刷），绝不覆盖既有闸键。
    """
    from services.defect_triage import VALID_GRADES
    from services.hull_thickness import verdict_for

    _ensure_schema()
    reading_mm = float(payload["reading_mm"])
    min_allow = float(payload["min_allow_mm"])
    if verdict is None:
        verdict = verdict_for(reading_mm, min_allow)
    now = _now()
    taken_at = payload.get("taken_at") or now
    ship_id = int(payload["ship_id"])
    zone_code = str(payload["zone_code"])
    plate_side = str(payload["plate_side"])
    gate_key = derive_gate_key(ship_id, zone_code, taken_at, payload.get("gate_key"))

    grade = str(payload.get("companion_grade") or "C").upper()
    if grade not in VALID_GRADES:
        raise GateError(f"伴生分级须在 A-D 内，收到：{grade}")

    with _WRITE_LOCK:
        with gate_tx() as conn:
            existing = fetch_one(
                conn,
                "SELECT id FROM dd12_crit_gate_snapshots WHERE gate_key = ?",
                (gate_key,),
            )
            if existing:
                raise GateKeyRejected(
                    f"闸键 {gate_key} 已写入坞检快照表，拒绝回刷（骨签 {BONE_SIGNATURE}）"
                )

            rid = _insert_reading(conn, payload, now, verdict)
            ship_name = _ship_name(conn, ship_id)
            window = build_sample_window(
                ship_id=ship_id, zone_code=zone_code, plate_side=plate_side,
                reading_mm=reading_mm, min_allow_mm=min_allow, verdict=verdict,
                taken_at=taken_at, gauge_serial=payload.get("gauge_serial", ""),
                measured_by=payload.get("measured_by", actor), reading_id=rid,
            )
            fingerprint = fingerprint_for(gate_key, window)

            gap = round(min_allow - reading_mm, 2)
            default_desc = (
                f"【临界测厚伴生闸·自动建档】{ship_name} {zone_code}/{plate_side} "
                f"临界样条：读数 {reading_mm}mm，最小允许 {min_allow}mm"
                f"（低于限值 {gap}mm，处于临界带）。样条值与缺陷详情同窗落库；"
                f"闸键 {gate_key}；骨签：{BONE_SIGNATURE}"
            )
            description = payload.get("companion_description") or default_desc
            defect_code = payload.get("companion_defect_code") or f"DEF-CRIT-{rid:05d}"
            location = payload.get("companion_location") or f"{zone_code} {plate_side}·临界样条伴生"
            defect_status = payload.get("companion_status") or "待复核"
            did = execute(
                conn,
                """
                INSERT INTO defect_grades
                (ship_id, defect_code, location, grade, description,
                 linked_reading_id, status, graded_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (ship_id, defect_code, location, grade, description,
                 rid, defect_status, now),
            )

            sid = execute(
                conn,
                """
                INSERT INTO dd12_crit_gate_snapshots
                (gate_key, cut_id, bone_signature, ship_id, reading_id, zone_code,
                 plate_side, reading_mm, min_allow_mm, verdict, sample_window_json,
                 fingerprint, gate_state, companion_defect_id, flush_count,
                 created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (gate_key, CUT_ID, BONE_SIGNATURE, ship_id, rid, zone_code, plate_side,
                 reading_mm, min_allow, verdict,
                 json.dumps(window, ensure_ascii=False), fingerprint,
                 STATE_COMPANION, did, now, now),
            )
            warning_text = (
                f"【临界预警指纹】{ship_name} {zone_code}/{plate_side} "
                f"样条 {reading_mm}mm<{min_allow}mm；闸键 {gate_key}"
            )
            execute(
                conn,
                """
                INSERT INTO dd12_crit_shadow_ledger
                (fingerprint, gate_key, cut_id, ledger_kind, shadow_kind, ship_id,
                 reading_id, warning_text, sample_json, companion_defect_id,
                 reconciled, reconciled_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (fingerprint, gate_key, CUT_ID, LEDGER_KIND, SHADOW_KIND_WARNING,
                 ship_id, rid, warning_text,
                 json.dumps(window, ensure_ascii=False), did, now, now),
            )
            execute(
                conn,
                "INSERT INTO audit_log (actor, action, entity, entity_id, detail, created_at) VALUES (?,?,?,?,?,?)",
                (actor, "reading", "thickness_readings", rid, verdict, now),
            )
            execute(
                conn,
                "INSERT INTO audit_log (actor, action, entity, entity_id, detail, created_at) VALUES (?,?,?,?,?,?)",
                (actor, "dd12_gate_companion", "dd12_crit_gate_snapshots", sid,
                 f"{gate_key}|companion_defect={did}|{BONE_SIGNATURE}", now),
            )

    card = gate_card(gate_key=gate_key) or {}
    return {
        "ok": True,
        "mode": "companion_filed",
        "gate_key": gate_key,
        "fingerprint": fingerprint,
        "reading_id": rid,
        "snapshot_id": sid,
        "companion_defect_id": did,
        "reading": card.get("sample") and _reading_by_id(rid),
        "companion": card.get("companion"),
        "shadow": card.get("shadow"),
        "card": card,
    }


def _reading_by_id(rid: int) -> dict[str, Any] | None:
    with db.connect() as conn:
        return fetch_one(conn, "SELECT * FROM thickness_readings WHERE id = ?", (rid,))


def plant_lamp_only_fixture(*, ship_id: int, gate_key: str,
                            zone_code: str = "C-YH18-DD12",
                            plate_side: str = "左舷",
                            reading_mm: float = 9.8,
                            min_allow_mm: float = 10.0,
                            actor: str = "dispatcher",
                            taken_at: str | None = None) -> dict[str, Any]:
    """挂伴生夹具「临界只亮灯无缺陷行」。

    写入临界样条（亮灯）+ 坞检快照（仅灯无行态）+ 旁路账册未对账指纹，
    但**不写** defect_grades —— 用于失败测甲/乙与现场补记12 复现。
    同 gate_key 重复挂接幂等返回既有闸卡。
    """
    from services.hull_thickness import verdict_for

    _ensure_schema()
    verdict = verdict_for(float(reading_mm), float(min_allow_mm))
    now = _now()
    taken_at = taken_at or now

    with _WRITE_LOCK:
        with gate_tx() as conn:
            existing = fetch_one(
                conn,
                "SELECT gate_key FROM dd12_crit_gate_snapshots WHERE gate_key = ?",
                (gate_key,),
            )
            if existing:
                return gate_card(gate_key=gate_key) or {}

            payload = {
                "ship_id": int(ship_id), "zone_code": zone_code,
                "plate_side": plate_side, "reading_mm": reading_mm,
                "min_allow_mm": min_allow_mm, "gauge_serial": "UT-DD12-FIX",
                "taken_at": taken_at, "measured_by": actor,
            }
            rid = _insert_reading(conn, payload, now, verdict)
            ship_name = _ship_name(conn, int(ship_id))
            window = build_sample_window(
                ship_id=int(ship_id), zone_code=zone_code, plate_side=plate_side,
                reading_mm=float(reading_mm), min_allow_mm=float(min_allow_mm),
                verdict=verdict, taken_at=taken_at, gauge_serial="UT-DD12-FIX",
                measured_by=actor, reading_id=rid,
            )
            fingerprint = fingerprint_for(gate_key, window)
            sid = execute(
                conn,
                """
                INSERT INTO dd12_crit_gate_snapshots
                (gate_key, cut_id, bone_signature, ship_id, reading_id, zone_code,
                 plate_side, reading_mm, min_allow_mm, verdict, sample_window_json,
                 fingerprint, gate_state, companion_defect_id, flush_count,
                 created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 1, ?, ?)
                """,
                (gate_key, CUT_ID, BONE_SIGNATURE, int(ship_id), rid, zone_code,
                 plate_side, float(reading_mm), float(min_allow_mm), verdict,
                 json.dumps(window, ensure_ascii=False), fingerprint,
                 STATE_LAMP_ONLY, now, now),
            )
            warning_text = (
                f"【仅灯无行影】{ship_name} {zone_code}/{plate_side} 临界灯亮但无伴生缺陷行；"
                f"样条 {reading_mm}mm<{min_allow_mm}mm；闸键 {gate_key}"
            )
            execute(
                conn,
                """
                INSERT INTO dd12_crit_shadow_ledger
                (fingerprint, gate_key, cut_id, ledger_kind, shadow_kind, ship_id,
                 reading_id, warning_text, sample_json, companion_defect_id,
                 reconciled, reconciled_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, NULL, ?)
                """,
                (fingerprint, gate_key, CUT_ID, LEDGER_KIND, SHADOW_KIND_LAMP_ONLY,
                 int(ship_id), rid, warning_text,
                 json.dumps(window, ensure_ascii=False), now),
            )
            execute(
                conn,
                "INSERT INTO audit_log (actor, action, entity, entity_id, detail, created_at) VALUES (?,?,?,?,?,?)",
                (actor, "dd12_fixture_lamp_only", "dd12_crit_gate_snapshots", sid,
                 f"{gate_key}|lamp_only_no_defect|{BONE_SIGNATURE}", now),
            )

    return gate_card(gate_key=gate_key) or {}


def _wait_snapshot(gate_key: str, timeout: float = 10.0) -> dict[str, Any] | None:
    deadline = time.monotonic() + timeout
    while True:
        with db.connect() as conn:
            snap = fetch_one(
                conn,
                "SELECT * FROM dd12_crit_gate_snapshots WHERE gate_key = ?",
                (gate_key,),
            )
        if snap:
            return snap
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.02)


def file_grading_for_gate(gate_key: str, payload: dict[str, Any], actor: str,
                          *, wait_for_gate: float = 10.0) -> dict[str, Any]:
    """分级建档边：按闸键与临界样条伴生收敛。

    闸已有自动伴生行 → 合并分级结果到**唯一**正式缺陷（不另立行、不盖指纹）；
    闸为仅灯无行态 → 此刻补建正式伴生缺陷并把旁影对账配对。
    """
    from services.defect_triage import VALID_GRADES

    _ensure_schema()
    grade = str(payload.get("grade") or "").upper()
    if grade and grade not in VALID_GRADES:
        raise GateError(f"分级须在 A-D 内，收到：{grade}")

    snap = _wait_snapshot(gate_key, timeout=wait_for_gate)
    if not snap:
        raise GateError(f"闸键 {gate_key} 不存在，分级建档无法伴生")

    now = _now()
    with _WRITE_LOCK:
        with gate_tx() as conn:
            snap = fetch_one(
                conn,
                "SELECT * FROM dd12_crit_gate_snapshots WHERE gate_key = ?",
                (gate_key,),
            )
            if not snap:
                raise GateError(f"闸键 {gate_key} 不存在，分级建档无法伴生")

            mode = "filed"
            did = snap.get("companion_defect_id")
            defect = _companion_dict(conn, did) if did else None

            if defect:
                mode = "merged"
                new_grade = grade or defect.get("grade") or "C"
                location = payload.get("location") or defect.get("location")
                description = payload.get("description") or defect.get("description")
                status = payload.get("status") or defect.get("status") or "待复核"
                execute(
                    conn,
                    """
                    UPDATE defect_grades
                    SET grade = ?, location = ?, description = ?, status = ?, graded_at = ?
                    WHERE id = ?
                    """,
                    (new_grade, location, description, status, now, defect["id"]),
                )
                did = int(defect["id"])
            else:
                defect_code = payload.get("defect_code") or f"DEF-GRADE-{snap.get('reading_id') or snap['id']:05d}"
                location = payload.get("location") or f"{snap['zone_code']} {snap['plate_side']}·分级补档"
                description = payload.get("description") or (
                    f"分级建档伴生闸键 {gate_key}：临界样条 {snap['zone_code']} "
                    f"读数 {snap['reading_mm']}mm/最小允许 {snap['min_allow_mm']}mm；"
                    f"骨签：{BONE_SIGNATURE}"
                )
                status = payload.get("status") or "待复核"
                did = execute(
                    conn,
                    """
                    INSERT INTO defect_grades
                    (ship_id, defect_code, location, grade, description,
                     linked_reading_id, status, graded_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (int(snap["ship_id"]), defect_code, location, grade or "C",
                     description, snap.get("reading_id"), status, now),
                )
                execute(
                    conn,
                    "UPDATE dd12_crit_gate_snapshots SET companion_defect_id = ?, "
                    "gate_state = ?, updated_at = ? WHERE id = ?",
                    (did, STATE_COMPANION, now, snap["id"]),
                )
                execute(
                    conn,
                    "UPDATE dd12_crit_shadow_ledger SET companion_defect_id = ?, "
                    "reconciled = 1, reconciled_at = ? WHERE gate_key = ?",
                    (did, now, gate_key),
                )

            execute(
                conn,
                "INSERT INTO audit_log (actor, action, entity, entity_id, detail, created_at) VALUES (?,?,?,?,?,?)",
                (actor, "dd12_gate_grade_" + mode, "defect_grades", did,
                 f"{gate_key}|grade={grade or '-'}|{BONE_SIGNATURE}", now),
            )
            defect = fetch_one(conn, "SELECT * FROM defect_grades WHERE id = ?", (did,))

    card = gate_card(gate_key=gate_key) or {}
    return {"ok": True, "mode": mode, "gate_key": gate_key,
            "defect": defect, "card": card, "companion_defect_id": did}


def _race_ship_id() -> int:
    with db.connect() as conn:
        row = fetch_one(conn, "SELECT id FROM ships WHERE imo_code = ?", (YH18_IMO,))
        if row:
            return int(row["id"])
        row = fetch_one(conn, "SELECT id FROM ships ORDER BY id LIMIT 1")
        return int(row["id"]) if row else 1


def run_dual_seat_race(gate_key: str = RACE_GATE_KEY, *, timeout: float = 30.0) -> dict[str, Any]:
    """双席脚本核心：测厚席与分级席同刻发起，验证伴生闸收敛与预警不互盖。"""
    _ensure_schema()
    ship_id = _race_ship_id()
    results: dict[str, Any] = {"seat_a": {}, "seat_b": {}}
    barrier = threading.Barrier(2)

    payload_a = {
        "ship_id": ship_id,
        "gate_key": gate_key,
        "zone_code": RACE_ZONE,
        "plate_side": RACE_SIDE,
        "reading_mm": RACE_READING_MM,
        "min_allow_mm": RACE_MIN_ALLOW_MM,
        "gauge_serial": "UT-RACE-DD12",
        "measured_by": "dispatcher",
        "companion_defect_code": f"DEF-CRIT-{_slug(gate_key)[:20]}",
    }
    payload_b = {
        "grade": "B",
        "location": f"{RACE_ZONE} {RACE_SIDE}·双席同刻分级",
        "description": (
            "双席同刻分级建档：与临界样条闸键伴生收敛，分级结果合并到唯一正式缺陷；"
            f"样条值 {RACE_READING_MM}mm 与缺陷详情同窗。骨签：{BONE_SIGNATURE}"
        ),
        "status": "待复核",
    }

    def seat_a() -> None:
        barrier.wait()
        try:
            bundle = record_critical_with_companion(payload_a, "dispatcher")
            results["seat_a"] = {"ok": True, **bundle}
        except Exception as exc:  # noqa: BLE001
            results["seat_a"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def seat_b() -> None:
        barrier.wait()
        try:
            graded = file_grading_for_gate(gate_key, payload_b, "dispatcher")
            results["seat_b"] = graded
        except Exception as exc:  # noqa: BLE001
            results["seat_b"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    t_a = threading.Thread(target=seat_a, name="dd12-seat-thickness")
    t_b = threading.Thread(target=seat_b, name="dd12-seat-grading")
    t_a.start()
    t_b.start()
    t_a.join(timeout=timeout)
    t_b.join(timeout=timeout)
    if t_a.is_alive() or t_b.is_alive():
        return {"ok": False, "gate_key": gate_key, "errors": ["双席线程超时未收敛"],
                "seat_a": results["seat_a"], "seat_b": results["seat_b"]}

    card = gate_card(gate_key=gate_key) or {}
    with db.connect() as conn:
        snap = fetch_one(conn,
                         "SELECT reading_id, companion_defect_id FROM dd12_crit_gate_snapshots WHERE gate_key=?",
                         (gate_key,))
        counts = {
            "readings": fetch_one(
                conn,
                "SELECT COUNT(*) AS n FROM thickness_readings WHERE id IN "
                "(SELECT reading_id FROM dd12_crit_gate_snapshots WHERE gate_key=?)",
                (gate_key,),
            )["n"],
            "snapshots": fetch_one(
                conn,
                "SELECT COUNT(*) AS n FROM dd12_crit_gate_snapshots WHERE gate_key=?",
                (gate_key,),
            )["n"],
            "fingerprints": fetch_one(
                conn,
                "SELECT COUNT(*) AS n FROM dd12_crit_shadow_ledger WHERE gate_key=?",
                (gate_key,),
            )["n"],
            "formal_defects": fetch_one(
                conn,
                "SELECT COUNT(*) AS n FROM defect_grades WHERE linked_reading_id = ?",
                (snap["reading_id"] if snap else -1,),
            )["n"],
        }

    fp_before = results["seat_a"].get("fingerprint")
    fp_after = card.get("fingerprint")
    did_a = results["seat_a"].get("companion_defect_id")
    did_b = (results["seat_b"].get("defect") or {}).get("id")
    seats_ok = bool(results["seat_a"].get("ok") and results["seat_b"].get("ok"))
    counts_ok = counts == {"readings": 1, "snapshots": 1, "fingerprints": 1,
                           "formal_defects": 1}
    converge_ok = did_a and did_a == did_b and card.get("green")
    fingerprint_kept = bool(fp_before and fp_before == fp_after)
    ok = bool(seats_ok and counts_ok and converge_ok and fingerprint_kept)

    return {
        "ok": ok,
        "gate_key": gate_key,
        "bone_signature": BONE_SIGNATURE,
        "tail_signature": TAIL_SIGNATURE,
        "seat_a": results["seat_a"],
        "seat_b": results["seat_b"],
        "card": card,
        "reading_id": (snap or {}).get("reading_id"),
        "companion_defect_id": did_a,
        "fingerprint_before": fp_before,
        "fingerprint_after": fp_after,
        "fingerprint_not_overwritten": fingerprint_kept,
        "counts": counts,
        "converged_defect_id": did_a if did_a == did_b else None,
    }


def reflush_storm(gate_key: str, seats: int = 8) -> dict[str, Any]:
    """同闸键并发回刷风暴：只允许一单落快照，其余全部拒回刷。"""
    _ensure_schema()
    ship_id = _race_ship_id()
    barrier = threading.Barrier(seats)
    outcomes: list[dict[str, Any]] = []
    lock = threading.Lock()
    payload = {
        "ship_id": ship_id,
        "gate_key": gate_key,
        "zone_code": f"C-STORM-{uuid.uuid4().hex[:6]}",
        "plate_side": "左舷",
        "reading_mm": 9.82,
        "min_allow_mm": 10.0,
    }

    def worker(idx: int) -> None:
        barrier.wait()
        try:
            bundle = record_critical_with_companion(payload, f"dispatcher-storm-{idx}")
            outcome = {"seat": idx, "accepted": True, "defect_id": bundle["companion_defect_id"]}
        except GateKeyRejected as exc:
            outcome = {"seat": idx, "accepted": False, "rejected": True, "error": str(exc)}
        except Exception as exc:  # noqa: BLE001
            outcome = {"seat": idx, "accepted": False, "rejected": False,
                       "error": f"{type(exc).__name__}: {exc}"}
        with lock:
            outcomes.append(outcome)

    threads = [threading.Thread(target=worker, args=(i,), name=f"dd12-storm-{i}")
               for i in range(seats)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    accepted = [o for o in outcomes if o.get("accepted")]
    rejected = [o for o in outcomes if o.get("rejected")]
    other_errors = [o for o in outcomes if not o.get("accepted") and not o.get("rejected")]
    with db.connect() as conn:
        snap_n = fetch_one(conn,
                           "SELECT COUNT(*) AS n FROM dd12_crit_gate_snapshots WHERE gate_key=?",
                           (gate_key,))["n"]
        reading_n = fetch_one(
            conn,
            "SELECT COUNT(*) AS n FROM thickness_readings r "
            "JOIN dd12_crit_gate_snapshots g ON g.reading_id = r.id "
            "WHERE g.gate_key = ?",
            (gate_key,),
        )["n"]
    return {
        "ok": len(accepted) == 1 and len(rejected) == seats - 1 and not other_errors
        and snap_n == 1 and reading_n == 1,
        "gate_key": gate_key,
        "seats": seats,
        "accepted": len(accepted),
        "rejected": len(rejected),
        "other_errors": other_errors,
        "snapshot_rows": snap_n,
        "reading_rows": reading_n,
        "outcomes": sorted(outcomes, key=lambda o: o["seat"]),
    }
