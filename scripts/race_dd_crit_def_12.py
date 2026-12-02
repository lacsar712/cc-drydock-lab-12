#!/usr/bin/env python3
"""双席脚本 race_dd_crit_def_12 —— drydock-12「临界测厚伴生缺陷闸」争用复测。

两席同刻发起：
  席A 测厚席：POST 语义的临界样条入账（闸键 race_dd_crit_def_12），
              闸内单事务写 样条 + 坞检快照 + 正式伴生缺陷 + 旁路指纹；
  席B 分级席：同闸键分级建档，与自动伴生行收敛合并。

同时复跑三红：
  失败测甲：夹具「临界只亮灯无缺陷行」→ 闸判不绿、对账列 breach；
  失败测乙：旁路指纹影不得被当成已建档 → 对账只认 defect_grades 正式集合；
  争用失败测：双席同刻不得双成粉饰、不得互盖预警（唯一行集 + 指纹不变）；
  附：同闸键 8 席回刷风暴 → 仅 1 单落快照，余皆拒回刷。

用法：
  python3 scripts/race_dd_crit_def_12.py            # 独立临时库
  DD12_RACE_KEEP_DB=1 python3 scripts/race_dd_crit_def_12.py

退出码 0 = 全部断言通过；末尾打印尾签 drydock-12。
骨签：drydock-12-临界测厚伴生缺陷闸
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

# 独立数据目录，必须在 import db 之前就位。
DATA_DIR = Path(os.environ.get("DD12_RACE_DATA") or tempfile.mkdtemp(prefix="race-dd-crit-def-12-"))
os.environ["DRYDOCK_DATA"] = str(DATA_DIR)

import db  # noqa: E402
import seed  # noqa: E402
from services import crit_gate as gate  # noqa: E402
from services.defect_triage import confirm_defect  # noqa: E402
from services.repair_ticket import close_work_order, open_work_order  # noqa: E402
from services.ship_registry import list_ships  # noqa: E402

RACE_KEY = gate.RACE_GATE_KEY  # race_dd_crit_def_12


class Report:
    def __init__(self) -> None:
        self.checks: list[dict] = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.checks.append({"name": name, "ok": bool(ok), "detail": detail})
        mark = "PASS" if ok else "FAIL"
        print(f"  [{mark}] {name}" + (f" —— {detail}" if detail else ""))
        return bool(ok)

    @property
    def all_ok(self) -> bool:
        return all(c["ok"] for c in self.checks)


def banner(title: str) -> None:
    print("\n" + "=" * 76)
    print(title)
    print("=" * 76)


def main() -> int:
    rep = Report()
    print("#" * 76)
    print(f"# 双席脚本 {RACE_KEY}")
    print(f"# 骨签：{gate.BONE_SIGNATURE}")
    print(f"# 数据目录：{DATA_DIR}")
    print("#" * 76)

    db.DB_PATH.unlink(missing_ok=True)
    seed.seed_data()
    yh18 = next(s for s in list_ships() if s["imo_code"] == gate.YH18_IMO)
    ship_id = int(yh18["id"])
    print(f"[锚定] 远航十八 id={ship_id} imo={gate.YH18_IMO}")

    # ------------------------------------------------------------------
    # 失败测甲：临界只亮灯无缺陷行
    # ------------------------------------------------------------------
    banner("失败测甲 · hull_thickness 源：临界只亮灯无缺陷行必须判红")
    key_jia = f"{RACE_KEY}-jia-lamp-only"
    card_jia = gate.plant_lamp_only_fixture(
        ship_id=ship_id, gate_key=key_jia, zone_code="C-RACE-JIA-18",
        reading_mm=9.8, min_allow_mm=10.0, actor="dispatcher",
    )
    rep.check("甲-亮灯事实", card_jia["sample"]["verdict"] == "临界",
              f"verdict={card_jia['sample']['verdict']} 读数={card_jia['sample']['reading_mm']}")
    rep.check("甲-闸态为仅灯无行", card_jia["gate_state"] == gate.STATE_LAMP_ONLY,
              card_jia["gate_state"])
    rep.check("甲-闸判不绿（禁假绿）", card_jia["green"] is False and card_jia["companion"] is None,
              f"green={card_jia['green']} companion={card_jia['companion']}")
    rep.check("甲-旁路指纹已落账", card_jia["shadow"] is not None
              and card_jia["shadow"]["shadow_kind"] == gate.SHADOW_KIND_LAMP_ONLY
              and int(card_jia["shadow"]["reconciled"]) == 0,
              card_jia["fingerprint"])

    recon1 = gate.reconcile_companions()
    rep.check("甲-对账列 breach", key_jia in recon1["breach_keys"] and recon1["ok"] is False,
              f"breach_keys={recon1['breach_keys']}")

    # ------------------------------------------------------------------
    # 失败测乙：影子不得被当成已建档绿；补档后才配对
    # ------------------------------------------------------------------
    banner("失败测乙 · defect_triage 源：旁影指纹≠已建档，分级详情只跟正式集合")
    key_yi = f"{RACE_KEY}-yi-shadow"
    card_yi = gate.plant_lamp_only_fixture(
        ship_id=ship_id, gate_key=key_yi, zone_code="C-RACE-YI-18",
        reading_mm=9.9, min_allow_mm=10.0, actor="dispatcher",
    )
    fps = [f for f in gate.fingerprint_board() if f["gate_key"] == key_yi]
    rep.check("乙-指纹集存在仅灯影", len(fps) == 1 and fps[0]["reconciled"] == 0,
              f"fingerprint={fps[0]['fingerprint'] if fps else None}")
    from services.defect_triage import list_defects
    formal_before = [d for d in list_defects(ship_id)
                     if d.get("linked_reading_id") == card_yi["reading_id"]]
    rep.check("乙-正式缺陷表为空（预警条不顶替分级详情）", formal_before == [],
              f"formal_rows={len(formal_before)}")
    recon_yi_before = gate.reconcile_companions()
    rep.check("乙-对账不把影算配对", key_yi in recon_yi_before["breach_keys"]
              and key_yi not in recon_yi_before["paired_keys"], "影子在 breach_keys 而非 paired_keys")

    graded = gate.file_grading_for_gate(
        key_yi,
        {"grade": "C", "location": "C-RACE-YI-18 左舷·乙案补档",
         "description": "乙案：伴生缺陷正式落库，样条值 9.9mm 与分级详情同窗",
         "status": "待复核"},
        "dispatcher",
    )
    card_yi_after = gate.gate_card(gate_key=key_yi)
    formal_after = [d for d in list_defects(ship_id)
                    if d.get("linked_reading_id") == card_yi["reading_id"]]
    rep.check("乙-补档后唯一正式缺陷", graded["mode"] == "filed" and len(formal_after) == 1
              and card_yi_after["green"] is True,
              f"mode={graded['mode']} formal_rows={len(formal_after)} green={card_yi_after['green']}")
    recon_yi_after = gate.reconcile_companions()
    rep.check("乙-补档后对账配对", key_yi in recon_yi_after["paired_keys"]
              and key_yi not in recon_yi_after["breach_keys"],
              f"paired={recon_yi_after['paired']} breach={recon_yi_after['breach_count']}")

    # ------------------------------------------------------------------
    # 争用失败测：双席同刻 race_dd_crit_def_12
    # ------------------------------------------------------------------
    banner(f"争用失败测 · 双席同刻：测厚入账 × 分级建档（闸键 {RACE_KEY}）")
    race = gate.run_dual_seat_race(RACE_KEY)
    print(json.dumps({
        "ok": race["ok"],
        "seat_a": {"ok": race["seat_a"].get("ok"), "error": race["seat_a"].get("error"),
                   "companion_defect_id": race["seat_a"].get("companion_defect_id"),
                   "fingerprint": race["seat_a"].get("fingerprint")},
        "seat_b": {"ok": race["seat_b"].get("ok"), "mode": race["seat_b"].get("mode"),
                   "error": race["seat_b"].get("error"),
                   "defect_id": (race["seat_b"].get("defect") or {}).get("id"),
                   "grade": (race["seat_b"].get("defect") or {}).get("grade")},
        "counts": race["counts"],
        "fingerprint_before": race["fingerprint_before"],
        "fingerprint_after": race["fingerprint_after"],
        "converged_defect_id": race["converged_defect_id"],
    }, ensure_ascii=False, indent=2))
    rep.check("争用-两席均成功", race["seat_a"].get("ok") and race["seat_b"].get("ok"),
              f"A_err={race['seat_a'].get('error')} B_err={race['seat_b'].get('error')}")
    rep.check("争用-行集唯一（样条/快照/指纹/缺陷各1）",
              race["counts"] == {"readings": 1, "snapshots": 1, "fingerprints": 1,
                                 "formal_defects": 1},
              json.dumps(race["counts"], ensure_ascii=False))
    rep.check("争用-双席收敛同一伴生缺陷", race["converged_defect_id"] is not None,
              f"did_a={race['companion_defect_id']} did_b={(race['seat_b'].get('defect') or {}).get('id')}")
    rep.check("争用-预警指纹未被互盖", race["fingerprint_not_overwritten"],
              f"{race['fingerprint_before']} == {race['fingerprint_after']}")
    rep.check("争用-闸卡判绿且分级合并为B", race["card"]["green"]
              and race["card"]["companion"]["grade"] == "B",
              f"grade={race['card']['companion']['grade']} state={race['card']['gate_state']}")

    # 修复工单源：竞速伴生缺陷确认 → 开工单 → 闭环，证明主链五页可接。
    did_race = int(race["companion_defect_id"])
    confirm_defect(did_race, "dispatcher")
    wo = open_work_order(
        {"ship_id": ship_id, "wo_no": f"WO-{RACE_KEY.upper()}",
         "defect_id": did_race, "trade": "船体",
         "scope_text": "race_dd_crit_def_12 临界伴生缺陷换板补强"},
        "dispatcher",
    )
    closed = close_work_order(int(wo["id"]), "dispatcher")
    rep.check("主链-竞速伴生缺陷可挂工单并闭环", wo["defect_id"] == did_race
              and closed["status"] == "已关闭", f"wo_no={wo['wo_no']} status={closed['status']}")

    # ------------------------------------------------------------------
    # 闸键拒回刷风暴
    # ------------------------------------------------------------------
    banner("附测 · 同闸键 8 席回刷风暴：闸键写快照并拒回刷")
    storm = gate.reflush_storm(f"{RACE_KEY}-reflush-storm", seats=8)
    print(json.dumps({k: v for k, v in storm.items() if k != "outcomes"},
                     ensure_ascii=False, indent=2))
    rep.check("拒回刷-仅1单接受、7单拒绝、快照1行", storm["ok"],
              f"accepted={storm['accepted']} rejected={storm['rejected']} "
              f"snapshot_rows={storm['snapshot_rows']} other={storm['other_errors']}")

    # ------------------------------------------------------------------
    # 边表 ↔ 主表 伴生对账 -12
    # ------------------------------------------------------------------
    banner("边表与主表伴生对账 -12（dd-f12 reconciliation）")
    final = gate.reconcile_companions()
    print(f"  骨签：{final['bone_signature']}")
    print(f"  快照闸键 checked={final['checked']}  正式配对 paired={final['paired']}  "
          f"未配对 breach_count={final['breach_count']}")
    print(f"  旁路指纹集 fingerprint_count={final['fingerprint_count']}  "
          f"未对账={len(final['unreconciled_fingerprint_keys'])}")
    print(f"  paired_keys={final['paired_keys']}")
    print(f"  breach_keys={final['breach_keys']}（甲夹具为保留的预期红态，用于证明闸不粉饰）")
    # 对账自身口径正确：乙已补档、竞速闸、风暴闸(成功单)均在 paired；甲仍 breach。
    rep.check("对账-乙/竞速/风暴成功闸均配对",
              key_yi in final["paired_keys"] and RACE_KEY in final["paired_keys"]
              and f"{RACE_KEY}-reflush-storm" in final["paired_keys"],
              "被选边（缺陷建档）全部入正式配对")
    rep.check("对账-甲仅灯夹具仍红（不被旁影洗白）", key_jia in final["breach_keys"],
              "现场补记12 红态可被持续检出")

    # ------------------------------------------------------------------
    # 汇总
    # ------------------------------------------------------------------
    banner(f"race_dd_crit_def_12 汇总：{sum(1 for c in rep.checks if c['ok'])}/{len(rep.checks)} PASS")
    for c in rep.checks:
        if not c["ok"]:
            print(f"  FAIL: {c['name']} —— {c['detail']}")
    report_path = Path(os.environ.get("DD12_RACE_REPORT", "/tmp/race_dd_crit_def_12_report.json"))
    try:
        report_path.write_text(json.dumps(
            {"script": "race_dd_crit_def_12", "bone_signature": gate.BONE_SIGNATURE,
             "tail_signature": gate.TAIL_SIGNATURE, "all_ok": rep.all_ok,
             "checks": rep.checks, "race": {k: v for k, v in race.items()
                                            if k not in ("card", "seat_a", "seat_b")},
             "reconcile": {k: v for k, v in final.items() if k != "breaches"}},
            ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        print(f"  报告已写入：{report_path}")
    except OSError as exc:
        print(f"  报告写入跳过：{exc}")

    if rep.all_ok:
        print("\n双席脚本 race_dd_crit_def_12 全部断言通过。")
        print(f"尾签：{gate.TAIL_SIGNATURE}")
        return 0
    print("\n双席脚本 race_dd_crit_def_12 存在失败断言。")
    print(f"尾签：{gate.TAIL_SIGNATURE}")
    return 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        print(f"尾签：{gate.TAIL_SIGNATURE if 'gate' in dir() else 'drydock-12'}")
        raise SystemExit(2)
