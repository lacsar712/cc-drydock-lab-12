"""drydock-12 现场补记12 伴生夹具。

夹具「临界只亮灯无缺陷行」：
  远航十八（IMO 9456677，种子船 id=2）的临界样条入账后，
  测厚页亮临界灯、预警板有条目，但缺陷正式集合（defect_grades）为空。

红阶段（闸落地前）用 plant_legacy_lamp_only() 走改动前的
hull_thickness.record_reading 直写路径打出仅灯空表，证据：
  /tmp/dd_f12_red_fixture.log（探针 exit=1，红态确认）
  /tmp/dd_f12_red_tests.log（test_dd_f12_a.py 六源全红）

闸落地后，仅灯态由主能力显式保留：services.crit_gate.plant_lamp_only_fixture()
写坞检快照表（gate_state=仅灯无行）+ 适航旁路账册影（FP12-*，reconciled=0），
但不写正式 defect_grades 行；reconcile_companions() 必须把该闸键判入 breach。
test_dd_f12_a.py 与 scripts/race_dd_crit_def_12.py 共用其中常量。

骨签：drydock-12-临界测厚伴生缺陷闸
尾签：drydock-12
"""
from __future__ import annotations

import os
import sys
import tempfile
import uuid
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

# 每个独立进程/探针使用独立数据目录，避免污染。
os.environ.setdefault("DRYDOCK_DATA", tempfile.mkdtemp(prefix="drydock-dd12-fixture-"))

BONE_SIGNATURE = "drydock-12-临界测厚伴生缺陷闸"
TAIL_SIGNATURE = "drydock-12"
CUT_ID = "dd-f12"

YH18_NAME = "远航十八"
YH18_IMO = "9456677"

# 9.8mm < 最小允许 10.0mm，但差距 0.2 < 0.5 -> verdict_for 判定「临界」。
LAMP_ZONE = "C-YH18-DD12"
LAMP_SIDE = "左舷"
LAMP_READING_MM = 9.8
LAMP_MIN_ALLOW_MM = 10.0
LAMP_GAUGE = "UT-DD12-18"
LAMP_ACTOR = "dispatcher"

# 竞速双席使用的固定闸键（双席脚本 race_dd_crit_def_12）。
RACE_GATE_KEY = "race_dd_crit_def_12"
RACE_ZONE = "C-RACE-DD12"
RACE_READING_MM = 9.7
RACE_MIN_ALLOW_MM = 10.0


def find_ship_by_imo(imo: str = YH18_IMO) -> dict:
    from services.ship_registry import list_ships

    for ship in list_ships():
        if str(ship.get("imo_code")) == imo:
            return ship
    raise RuntimeError(f"种子船 {imo}（{YH18_NAME}）未找到")


def bootstrap_seed() -> dict:
    """在当前 DRYDOCK_DATA 上建表并播种，返回远航十八船行。"""
    import db
    import seed

    db.init_schema()
    seed.seed_data()
    return find_ship_by_imo()


def lamp_only_payload(ship_id: int | None = None, **overrides) -> dict:
    ship = find_ship_by_imo() if ship_id is None else {"id": ship_id}
    payload = {
        "ship_id": int(ship["id"]),
        "zone_code": LAMP_ZONE,
        "plate_side": LAMP_SIDE,
        "reading_mm": LAMP_READING_MM,
        "min_allow_mm": LAMP_MIN_ALLOW_MM,
        "gauge_serial": LAMP_GAUGE,
        "measured_by": LAMP_ACTOR,
    }
    payload.update(overrides)
    return payload


def plant_legacy_lamp_only() -> dict:
    """红阶段历史路径：用改动前的测厚入账路径打出「亮灯无行」红态。

    只写 thickness_readings（+audit），不写任何 defect_grades。
    返回 reading、预警板命中、缺陷表命中，便于先见红。

    注意：伴生闸落地后 hull_thickness.record_reading 对「临界」会改走
    crit_gate.record_critical_with_companion 自动建档，此函数不再产出
    仅灯空表。需要在现行代码上复现保留的红态，请用
    crit_gate.plant_lamp_only_fixture（见 probe()）。
    """
    from services.defect_triage import list_defects
    from services.hull_thickness import record_reading, thickness_alert_board

    ship = bootstrap_seed()
    payload = lamp_only_payload(int(ship["id"]))
    reading = record_reading(payload, LAMP_ACTOR)

    board = thickness_alert_board()
    lamp_hits = [
        row
        for row in board
        if row.get("ship_name") == YH18_NAME
        and row.get("zone_code") == LAMP_ZONE
        and row.get("verdict") == "临界"
    ]
    defects = list_defects(int(ship["id"]))
    defect_hits = [d for d in defects if d.get("linked_reading_id") == reading.get("id")]
    return {
        "ship": ship,
        "reading": reading,
        "lamp_hits": lamp_hits,
        "defects_for_ship": defects,
        "companion_defect_hits": defect_hits,
        "red_state": bool(lamp_hits) and not defect_hits,
    }


def probe() -> int:
    """挂伴生夹具打出「临界只亮灯无缺陷行」，并验证对账闸持续判红。

    现行红态由 crit_gate.plant_lamp_only_fixture 构造：
    快照 gate_state=仅灯无行、旁影 FP12-* 未对账、正式缺陷表零伴生行；
    reconcile_companions() 必须把该闸键列入 breach_keys、ok=False。
    探针以 exit=1 表示「红态如预期打出且被闸检出」（与红阶段探针语义一致）。
    """
    from services import crit_gate
    from services.defect_triage import list_defects

    print("=" * 72)
    print(f"夹具探针：{BONE_SIGNATURE}")
    print(f"数据目录：{os.environ['DRYDOCK_DATA']}")
    ship = bootstrap_seed()
    gate_key = f"dd-f12-fixture-probe-{uuid.uuid4().hex[:8]}"
    card = crit_gate.plant_lamp_only_fixture(
        ship_id=int(ship["id"]),
        gate_key=gate_key,
        zone_code=LAMP_ZONE,
        plate_side=LAMP_SIDE,
        reading_mm=LAMP_READING_MM,
        min_allow_mm=LAMP_MIN_ALLOW_MM,
        actor=LAMP_ACTOR,
    )
    rid = card["reading_id"]
    sample = card.get("sample") or {}
    defects = list_defects(int(ship["id"]))
    linked = [d for d in defects if d.get("linked_reading_id") == rid]
    report = crit_gate.reconcile_companions()

    print(
        f"[入账] 远航十八 样条 {sample.get('zone_code')}/{sample.get('plate_side')} "
        f"读数 {sample.get('reading_mm')}mm / 最小允许 {sample.get('min_allow_mm')}mm "
        f"判定={sample.get('verdict')} reading_id={rid} gate_key={gate_key}"
    )
    print(f"[亮灯] 闸卡状态={card.get('gate_state')} green={card.get('green')} "
          f"指纹={card.get('fingerprint')}（旁影对账={ (card.get('shadow') or {}).get('reconciled') }）")
    print(f"[缺陷表] 远航十八 defect_grades 共 {len(defects)} 行；"
          f"本样条伴生缺陷命中 {len(linked)} 行；card.companion={card.get('companion')}")
    print(f"[对账-12] checked={report['checked']} paired={report['paired']} "
          f"breach={report['breach_count']} ok={report['ok']} breach_keys={report['breach_keys']}")

    red_state = (
        card.get("gate_state") == crit_gate.STATE_LAMP_ONLY
        and card.get("companion") is None
        and card.get("green") is False
        and str(card.get("fingerprint", "")).startswith("FP12-")
        and not linked
        and gate_key in report.get("breach_keys", [])
        and report.get("ok") is False
    )
    if red_state:
        print("[红态确认] 临界只亮灯、缺陷空表 —— 伴生夹具成立，闸与对账均判红，旁影未顶替建档。")
        print("尾签：drydock-12")
        return 1
    print("[意外] 伴生夹具未打出可被对账检出的仅灯空表红态，请检查夹具/闸。")
    return 2


if __name__ == "__main__":
    raise SystemExit(probe())
