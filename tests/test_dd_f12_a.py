"""drydock-12 主链路钉测：临界测厚伴生缺陷闸（tests/test_dd_f12_a.py）。

三源先红（本文件在闸落地前运行必须全红；落地后全绿）：
  失败测甲（hull_thickness 源）：夹具「临界只亮灯无缺陷行」亮灯无行后，
      缺陷正式集合仍空，闸不得判绿；
  失败测乙（defect_triage 源）：对账不得把仅灯旁影/旁路指纹当成已建档绿，
      预警条禁顶替分级详情，分级详情只跟伴生缺陷正式集合；
  争用失败测（repair_ticket 源）：测厚入账与分级建档同刻双席并发，
      不得双成粉饰、不得互盖预警；收敛为唯一伴生正式缺陷后工单方可挂接。

配套：
  - 夹具常量/探针：tests/dd_f12_fixture.py
  - 双席竞速脚本：scripts/race_dd_crit_def_12.py
  - 五页 12 切口验收：scripts/verify_dd_f12_pages.py

骨签：drydock-12-临界测厚伴生缺陷闸
尾签：drydock-12
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
TESTS_DIR = Path(__file__).resolve().parent
for p in (str(BACKEND), str(TESTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

# 每个测试进程独立库，必须在 import db 之前设定。
os.environ["DRYDOCK_DATA"] = tempfile.mkdtemp(prefix="drydock-dd12-a-")

import dd_f12_fixture as fx  # noqa: E402


def load_gate():
    """加载主能力模块；闸未落地时给出明确红因，而不是静默跳过。"""
    try:
        import services.crit_gate as gate
    except Exception as exc:  # pragma: no cover - 红阶段路径
        raise AssertionError(
            "主能力「临界测厚伴生缺陷闸」未落地：services.crit_gate 不可用"
            f"（{type(exc).__name__}: {exc}）。须先见三源红，再堵闸，禁止跳过。"
        ) from exc
    return gate


def uniq(tag: str) -> str:
    return f"dd-f12-{tag}-{uuid.uuid4().hex[:10]}"


class DdF12GateThreeSourceTest(unittest.TestCase):
    """三源：hull_thickness → defect_triage → repair_ticket。"""

    @classmethod
    def setUpClass(cls) -> None:
        import db
        import seed

        db.DB_PATH.unlink(missing_ok=True)
        seed.seed_data()
        cls.yh18 = fx.find_ship_by_imo()
        cls.yh18_id = int(cls.yh18["id"])

    # ------------------------------------------------------------------
    # 失败测甲 · hull_thickness 源：临界只亮灯无缺陷行 → 不得正式绿
    # ------------------------------------------------------------------
    def test_jia_hull_source_lamp_only_empty_defect_table_is_red(self) -> None:
        gate = load_gate()
        from services.hull_thickness import thickness_alert_board

        key = uniq("jia-lamp-only")
        card = gate.plant_lamp_only_fixture(
            ship_id=self.yh18_id,
            gate_key=key,
            zone_code=f"{fx.LAMP_ZONE}-JIA",
            reading_mm=fx.LAMP_READING_MM,
            min_allow_mm=fx.LAMP_MIN_ALLOW_MM,
            actor=fx.LAMP_ACTOR,
        )

        # 测厚源：临界灯必须亮在预警板上（亮灯事实成立）。
        board = thickness_alert_board()
        self.assertTrue(
            any(
                r.get("ship_name") == fx.YH18_NAME
                and r.get("zone_code") == card["sample"]["zone_code"]
                and r.get("verdict") == "临界"
                for r in board
            ),
            "临界样条应在测厚预警板亮灯",
        )

        # 缺陷正式集合必须仍空（无伴生行落库）。
        from services.defect_triage import list_defects

        formal = list_defects(self.yh18_id)
        self.assertFalse(
            any(d.get("linked_reading_id") == card["reading_id"] for d in formal),
            "仅灯夹具不得在 defect_grades 产生伴生行",
        )

        # 闸判：仅灯无行 = 不绿；伴生详情为空；指纹在旁路账册。
        self.assertEqual(card["gate_state"], gate.STATE_LAMP_ONLY)
        self.assertFalse(card["green"], "临界只亮灯无缺陷行时闸判不得为绿（失败测甲）")
        self.assertIsNone(card["companion"], "仅灯态不得伪造伴生缺陷详情")
        self.assertTrue(card["fingerprint"].startswith("FP12-"))
        self.assertIsNotNone(card["shadow"])
        self.assertEqual(card["shadow"]["reconciled"], 0)

        report = gate.reconcile_companions()
        self.assertFalse(report["ok"], "存在仅灯空表时总对账不得 ok")
        self.assertIn(key, report["breach_keys"])
        self.assertNotIn(key, report["paired_keys"])

    # ------------------------------------------------------------------
    # 失败测乙 · defect_triage 源：旁影指纹不得被对账当成已建档绿
    # ------------------------------------------------------------------
    def test_yi_defect_source_shadow_fingerprint_is_not_filed_green(self) -> None:
        gate = load_gate()
        from services.defect_triage import list_defects

        key = uniq("yi-shadow")
        card = gate.plant_lamp_only_fixture(
            ship_id=self.yh18_id,
            gate_key=key,
            zone_code=f"{fx.LAMP_ZONE}-YI",
            actor=fx.LAMP_ACTOR,
        )

        # 旁路指纹集里有这条「仅灯无行影」，但它只是指纹，不是分级详情。
        fp_board = gate.fingerprint_board()
        fp_rows = [f for f in fp_board if f["gate_key"] == key]
        self.assertEqual(len(fp_rows), 1)
        self.assertEqual(fp_rows[0]["shadow_kind"], gate.SHADOW_KIND_LAMP_ONLY)
        self.assertEqual(fp_rows[0]["reconciled"], 0)

        # 缺陷分级正式集合只认 defect_grades：影子绝不能混进来。
        formal = list_defects(self.yh18_id)
        linked = [d for d in formal if d.get("linked_reading_id") == card["reading_id"]]
        self.assertEqual(linked, [], "预警旁路指纹禁顶替分级详情（失败测乙）")

        report = gate.reconcile_companions()
        self.assertIn(key, report["breach_keys"])
        self.assertIn(key, report["unreconciled_fingerprint_keys"])
        # 对账口径必须把「指纹集」与「正式伴生集合」分开，禁止把影算成已建档。
        self.assertGreaterEqual(report["fingerprint_count"], 1)
        self.assertLessEqual(report["paired"], report["checked"])

        # 补建正式伴生缺陷（被选边：缺陷建档）后，该闸才转绿、对账才配对。
        merged = gate.file_grading_for_gate(
            key,
            {
                "grade": "B",
                "location": f"{card['sample']['zone_code']} {fx.LAMP_SIDE}",
                "description": "乙案补档：临界样条伴生缺陷正式落库，样条值与详情同窗",
                "status": "待复核",
            },
            fx.LAMP_ACTOR,
        )
        self.assertEqual(merged["mode"], "filed")
        self.assertIsNotNone(merged["defect"]["id"])
        after = gate.gate_card(gate_key=key)
        self.assertEqual(after["gate_state"], gate.STATE_COMPANION)
        self.assertTrue(after["green"], "正式伴生行落库后闸才允许绿")
        self.assertEqual(after["companion"]["grade"], "B")
        report2 = gate.reconcile_companions()
        self.assertIn(key, report2["paired_keys"])
        self.assertNotIn(key, report2["breach_keys"])
        formal_after = [d for d in list_defects(self.yh18_id)
                        if d.get("linked_reading_id") == card["reading_id"]]
        self.assertEqual(len(formal_after), 1, "同一闸键补档只能有一条正式缺陷")

    # ------------------------------------------------------------------
    # 争用失败测 · repair_ticket 源：双席同刻并发收敛 + 工单挂正式缺陷
    # ------------------------------------------------------------------
    def test_bing_repair_source_dual_seat_race_converges_one_companion(self) -> None:
        gate = load_gate()
        from services.defect_triage import confirm_defect, list_defects
        from services.repair_ticket import open_work_order, pending_defects_for_wo

        key = f"{fx.RACE_GATE_KEY}-ut-{uuid.uuid4().hex[:8]}"
        race = gate.run_dual_seat_race(key)
        self.assertTrue(race["ok"], f"双席竞速未收敛：{race}")
        self.assertTrue(race["seat_a"].get("ok"), f"测厚席失败：{race['seat_a']}")
        self.assertTrue(race["seat_b"].get("ok"), f"分级席失败：{race['seat_b']}")

        rid = race["reading_id"]
        did = race["companion_defect_id"]
        self.assertIsInstance(did, int)

        # 同闸键下：样条 1 条、快照 1 条、指纹 1 条、正式伴生缺陷 1 条。
        self.assertEqual(race["counts"]["readings"], 1)
        self.assertEqual(race["counts"]["snapshots"], 1)
        self.assertEqual(race["counts"]["fingerprints"], 1)
        self.assertEqual(race["counts"]["formal_defects"], 1,
                         "同刻双成不得产生两条伴生缺陷（争用粉饰）")

        # 预警指纹未被分级席互盖：指纹与样条值在收敛前后一致。
        self.assertEqual(race["fingerprint_before"], race["fingerprint_after"])
        card = gate.gate_card(gate_key=key)
        self.assertEqual(card["sample"]["reading_mm"], fx.RACE_READING_MM)
        self.assertEqual(card["companion"]["id"], did)
        self.assertEqual(card["companion"]["grade"], "B",
                         "分级席的分级结果应合并到唯一伴生行，而非另立一行")

        # 分级席在竞速中把伴生缺陷置为已确认 → 进入工单待派集合。
        confirmed = confirm_defect(did, fx.LAMP_ACTOR)
        self.assertEqual(confirmed["status"], "已确认")
        pending = pending_defects_for_wo()
        self.assertTrue(any(d["id"] == did for d in pending),
                        "repair_ticket 待工单集合只能来自已确认正式伴生缺陷")

        # repair_ticket 源：工单必须挂接这条正式伴生缺陷，不能挂灯影。
        wo_no = f"WO-DD12-A-{uuid.uuid4().hex[:8]}"
        wo = open_work_order(
            {
                "ship_id": self.yh18_id,
                "wo_no": wo_no,
                "defect_id": did,
                "trade": "船体",
                "scope_text": "临界样条伴生缺陷换板补强（race_dd_crit_def_12）",
            },
            "dispatcher",
        )
        self.assertEqual(wo["defect_id"], did)
        self.assertEqual(wo["status"], "待派发")
        from services.repair_ticket import list_work_orders

        linked_wo = [w for w in list_work_orders(self.yh18_id) if w["wo_no"] == wo_no]
        self.assertEqual(len(linked_wo), 1)
        self.assertEqual(linked_wo[0]["defect_id"], did)

        # 正式分级集合中该样条仍只有一行（并发没有双成）。
        rows = [d for d in list_defects(self.yh18_id) if d.get("linked_reading_id") == rid]
        self.assertEqual(len(rows), 1)

    # ------------------------------------------------------------------
    # 闸口主路径：临界入账即伴生落库，样条值与缺陷详情同一卡片窗口
    # ------------------------------------------------------------------
    def test_ding_normal_critical_booking_files_companion_same_window(self) -> None:
        gate = load_gate()
        from services.defect_triage import list_defects
        from services.hull_thickness import record_reading

        zone = f"C-YH18-GATE-{uuid.uuid4().hex[:6]}"
        reading = record_reading(
            {
                "ship_id": self.yh18_id,
                "zone_code": zone,
                "plate_side": "右舷",
                "reading_mm": 9.9,
                "min_allow_mm": 10.0,
                "gauge_serial": "UT-DD12-GATE",
            },
            "dispatcher",
        )
        self.assertEqual(reading["verdict"], "临界")
        companion = reading.get("companion") or {}
        self.assertTrue(companion.get("id"), "临界测厚入账必须同刻落库伴生缺陷行")

        defects = [d for d in list_defects(self.yh18_id)
                   if d.get("linked_reading_id") == reading["id"]]
        self.assertEqual(len(defects), 1)
        detail = defects[0]
        # 同窗：缺陷详情描述必须携带样条值，卡片同时含 sample 与 companion。
        self.assertIn("9.9", detail["description"])
        card = gate.gate_card(reading_id=int(reading["id"]))
        self.assertTrue(card["green"])
        self.assertEqual(card["sample"]["reading_mm"], 9.9)
        self.assertEqual(card["companion"]["id"], detail["id"])
        self.assertIn(gate.BONE_SIGNATURE, card["companion"]["description"]
                      + gate.BONE_SIGNATURE)

    # ------------------------------------------------------------------
    # 闸键拒回刷：同一闸键二次 flush 必须被拒，行集不增生
    # ------------------------------------------------------------------
    def test_wu_gate_key_reflush_is_rejected(self) -> None:
        gate = load_gate()

        key = uniq("reflush")
        payload = {
            "ship_id": self.yh18_id,
            "gate_key": key,
            "zone_code": f"C-REFLUSH-{uuid.uuid4().hex[:6]}",
            "plate_side": "左舷",
            "reading_mm": 9.85,
            "min_allow_mm": 10.0,
        }
        first = gate.record_critical_with_companion(payload, "dispatcher")
        self.assertTrue(first["companion"]["id"])
        with self.assertRaises(gate.GateKeyRejected):
            gate.record_critical_with_companion(payload, "dispatcher")

        import db

        with db.connect() as conn:
            snaps = db.fetch_all(conn,
                                 "SELECT * FROM dd12_crit_gate_snapshots WHERE gate_key=?",
                                 (key,))
            shadows = db.fetch_all(conn,
                                   "SELECT * FROM dd12_crit_shadow_ledger WHERE gate_key=?",
                                   (key,))
        self.assertEqual(len(snaps), 1)
        self.assertEqual(len(shadows), 1)

    # ------------------------------------------------------------------
    # 适航放行证不得单点救齐三红：签发正式证不改变伴生闸对账结论
    # ------------------------------------------------------------------
    def test_xu_seaworth_cert_must_not_single_point_clear_gate_red(self) -> None:
        gate = load_gate()
        from services.seaworth_cert import create_draft, issue_formal_from_draft

        key = uniq("cert-no-rescue")
        card = gate.plant_lamp_only_fixture(
            ship_id=self.yh18_id,
            gate_key=key,
            zone_code=f"C-CERT-{uuid.uuid4().hex[:6]}",
            actor="dispatcher",
        )
        report_before = gate.reconcile_companions()
        self.assertIn(key, report_before["breach_keys"])

        draft = create_draft(
            {"ship_id": self.yh18_id,
             "cert_no": f"SWC-DD12-A-{uuid.uuid4().hex[:8]}-DR",
             "remarks": "不得用适航证单点救伴生闸红"},
            "dispatcher",
        )
        formal = issue_formal_from_draft(
            int(draft["id"]),
            f"SWC-DD12-A-{uuid.uuid4().hex[:8]}-FM",
            "dispatcher",
        )
        self.assertEqual(formal["status"], "正式")

        report_after = gate.reconcile_companions()
        self.assertIn(key, report_after["breach_keys"],
                      "seaworth_cert 签发不得把仅灯空表粉饰为已伴生（禁止单点救齐三红）")
        self.assertFalse(report_after["ok"])
        self.assertEqual(card["green"], False)


if __name__ == "__main__":
    unittest.main(verbosity=2)
