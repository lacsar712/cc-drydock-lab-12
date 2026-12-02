#!/usr/bin/env python3
"""五页 12 切口验收脚本（收工按 测厚→缺陷分级→修复工单→适航放行证→出坞贯验 核 12 切口）。

真起 uvicorn + SQLite + 真翻页（urllib + cookie 会话），不是服务层直调：
  先在独立数据目录播种，并挂现场补记12 夹具
  「远航十八临界样条 C-YH18-FIELD12 亮灯、缺陷表空」；
  再以 dispatcher/observer 双账号走五页与 API，逐项核 12 个切口。

用法：
  python3 scripts/verify_dd_f12_pages.py [port]
退出码 0 = 12/12 切口通过；末尾打印尾签 drydock-12。
骨签：drydock-12-临界测厚伴生缺陷闸
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
sys.path.insert(0, str(BACKEND))

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else int(os.environ.get("DD12_VERIFY_PORT", "12942"))
HOST = "127.0.0.1"
BASE = f"http://{HOST}:{PORT}"

DATA_DIR = Path(tempfile.mkdtemp(prefix="dd-f12-pages-"))
os.environ["DRYDOCK_DATA"] = str(DATA_DIR)
os.environ["DRYDOCK_FRONTEND"] = str(FRONTEND)

import db  # noqa: E402
import seed  # noqa: E402
from services import crit_gate as gate  # noqa: E402

FIELD_KEY = "dd-f12-field-note-12"
CHAIN_KEY = "dd-f12-chain-healthy"
TS = time.strftime("%H%M%S")


class Http:
    def __init__(self) -> None:
        self.cj = CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cj))

    def request(self, method: str, path: str, *, body=None, form: dict | None = None):
        url = BASE + path
        headers = {}
        data = None
        if form is not None:
            data = urllib.parse.urlencode(form).encode("utf-8")
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=20) as resp:
                raw = resp.read().decode("utf-8")
                status = resp.status
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            status = exc.code
        try:
            return status, json.loads(raw)
        except json.JSONDecodeError:
            return status, raw

    def get(self, path: str):
        return self.request("GET", path)

    def post_json(self, path: str, body: dict):
        return self.request("POST", path, body=body)

    def login(self, username: str, password: str) -> bool:
        status, _ = self.request("POST", "/login", form={"username": username, "password": password})
        status2, payload = self.get("/api/ships")
        return status2 == 200 and isinstance(payload, dict) and "items" in payload


class Cuts:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    def add(self, cid: str, name: str, ok: bool, detail: str = "") -> bool:
        self.rows.append({"cid": cid, "name": name, "ok": bool(ok), "detail": detail})
        print(f"[{ 'PASS' if ok else 'FAIL' }] {cid} {name}" + (f" —— {detail}" if detail else ""))
        return bool(ok)

    @property
    def passed(self) -> int:
        return sum(1 for r in self.rows if r["ok"])


def wait_server(timeout: float = 40.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(BASE + "/login", timeout=5) as resp:
                if resp.status == 200:
                    return True
        except Exception:  # noqa: BLE001
            time.sleep(0.5)
    return False


def main() -> int:
    cuts = Cuts()
    print("#" * 78)
    print("# 五页 12 切口验收：测厚 → 缺陷分级 → 修复工单 → 适航放行证 → 出坞贯验")
    print(f"# 骨签：{gate.BONE_SIGNATURE}")
    print(f"# 目标：{BASE}  数据目录：{DATA_DIR}")
    print("#" * 78)

    # ---- 预置现场补记12 夹具：远航十八临界样条亮灯、缺陷表空 ----
    db.init_schema()
    seed.seed_data()
    field_card = gate.plant_lamp_only_fixture(
        ship_id=2, gate_key=FIELD_KEY, zone_code="C-YH18-FIELD12",
        plate_side="左舷", reading_mm=9.8, min_allow_mm=10.0, actor="dispatcher",
    )
    print(f"[夹具] 已挂「临界只亮灯无缺陷行」：key={FIELD_KEY} reading_id={field_card['reading_id']}")

    log_path = Path("/tmp/dd_f12_uvicorn_verify.log")
    log_fh = log_path.open("wb")
    env = os.environ.copy()
    env["PYTHONPATH"] = str(BACKEND) + (os.pathsep + env.get("PYTHONPATH", "") if env.get("PYTHONPATH") else "")
    env["DRYDOCK_DATA"] = str(DATA_DIR)
    env["DRYDOCK_FRONTEND"] = str(FRONTEND)
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", HOST, "--port", str(PORT),
         "--app-dir", str(BACKEND)],
        cwd=str(BACKEND), env=env, stdout=log_fh, stderr=subprocess.STDOUT,
    )
    try:
        if not wait_server():
            print("服务器未就绪，uvicorn 日志尾部：")
            print(log_path.read_text(errors="replace")[-3000:])
            return 2

        disp = Http()
        if not disp.login("dispatcher", "drydock"):
            print("dispatcher 登录失败")
            return 2
        obs = Http()
        if not obs.login("observer", "drydock"):
            print("observer 登录失败")
            return 2
        print("[登录] dispatcher(写) 与 observer(只读) 双会话就绪\n")

        # C01 测厚页骨架 + 骨签 + 卡片容器/脚本
        st, html = disp.get("/hull-thickness")
        st_js, js = disp.get("/static/js/pages/hull_thickness.js")
        cuts.add("C01", "船体测厚页卡片骨架可见（容器+骨签+闸API）",
                 st == 200 and 'id="crit-gate-cards"' in html
                 and gate.BONE_SIGNATURE in html and st_js == 200
                 and "/api/crit-gate/overview" in js and "renderGateCards" in js,
                 f"page={st} js={st_js}")

        # C02 测厚 API 亮灯样条（现场夹具）
        st, payload = disp.get("/api/thickness?ship_id=2")
        items = payload.get("items", []) if isinstance(payload, dict) else []
        field_reading = next((r for r in items if r.get("zone_code") == "C-YH18-FIELD12"), None)
        cuts.add("C02", "测厚API含远航十八临界样条且判定临界（亮灯）",
                 st == 200 and field_reading is not None and field_reading.get("verdict") == "临界",
                 f"zone={field_reading and field_reading.get('zone_code')} verdict={field_reading and field_reading.get('verdict')}")

        # C03 闸卡：夹具红口（仅灯无行）
        st, ov = disp.get("/api/crit-gate/overview?ship_id=2")
        cards = ov.get("items", []) if isinstance(ov, dict) else []
        field_card_api = next((c for c in cards if c.get("gate_key") == FIELD_KEY), None)
        cuts.add("C03", "闸卡识别现场夹具为仅灯无行·闸红且无伴生详情",
                 st == 200 and field_card_api is not None and field_card_api["green"] is False
                 and field_card_api["gate_state"] == "仅灯无行" and field_card_api["companion"] is None
                 and str(field_card_api.get("fingerprint", "")).startswith("FP12-"),
                 f"state={field_card_api and field_card_api.get('gate_state')} fp={field_card_api and field_card_api.get('fingerprint')}")

        # C04 缺陷分级页卡片容器 + 正式集合不含灯影
        st, dhtml = disp.get("/defect-grading")
        st_djs, djs = disp.get("/static/js/pages/defect_grading.js")
        st, defects = disp.get("/api/defects?ship_id=2")
        dlist = defects.get("items", []) if isinstance(defects, dict) else []
        shadow_in_formal = [d for d in dlist if d.get("linked_reading_id") == field_card["reading_id"]]
        cuts.add("C04", "缺陷分级页卡片可见且正式集合不掺仅灯影",
                 st == 200 and 'id="companion-cards"' in dhtml and 'id="shadow-fingerprints"' in dhtml
                 and gate.BONE_SIGNATURE in dhtml and st_djs == 200
                 and "/api/crit-gate/overview" in djs and "renderFingerprintChips" in djs
                 and st == 200 and shadow_in_formal == [],
                 f"formal_rows_for_fixture={len(shadow_in_formal)}")

        # C05 新临界入账 → 自动伴生；同闸键回刷 → 409 拒回刷
        chain_body = {"ship_id": 2, "gate_key": CHAIN_KEY, "zone_code": "C-YH18-CHAIN12",
                      "plate_side": "右舷", "reading_mm": 9.7, "min_allow_mm": 10.0,
                      "gauge_serial": "UT-DD12-CHAIN"}
        st, created = disp.post_json("/api/thickness", chain_body)
        item = created.get("item", {}) if isinstance(created, dict) else {}
        did = (item.get("companion") or {}).get("id")
        st2, reflush = disp.post_json("/api/thickness", chain_body)
        cuts.add("C05", "临界入账同刻伴生落库；同闸键回刷被拒(409)",
                 st == 201 and item.get("verdict") == "临界" and bool(did)
                 and "9.7" in str((item.get("companion") or {}).get("description", ""))
                 and st2 == 409 and isinstance(reflush, dict)
                 and reflush.get("code") == "gate_key_reflush_rejected",
                 f"create={st} did={did} reflush={st2} code={reflush.get('code') if isinstance(reflush, dict) else reflush}")

        # C06 健康闸卡同窗 + 对账口径
        st, ov2 = disp.get("/api/crit-gate/overview?ship_id=2")
        cards2 = ov2.get("items", [])
        chain_card = next((c for c in cards2 if c.get("gate_key") == CHAIN_KEY), None)
        st, rec = disp.get("/api/crit-gate/reconcile")
        cuts.add("C06", "健康闸卡样条值与缺陷详情同窗且对账配对",
                 st == 200 and chain_card is not None and chain_card["green"] is True
                 and chain_card["sample"]["reading_mm"] == 9.7
                 and chain_card["companion"]["id"] == did
                 and "9.7" in chain_card["companion"]["description"]
                 and int(chain_card["shadow"]["reconciled"]) == 1
                 and CHAIN_KEY in rec.get("paired_keys", [])
                 and FIELD_KEY in rec.get("breach_keys", []),
                 f"green={chain_card and chain_card['green']} paired={rec.get('paired')} breach={rec.get('breach_count')}")

        # C07 分级确认 → 修复工单挂接
        cfm_st, conf = disp.post_json(f"/api/defects/{did}/confirm", {})
        pg_st, ro_html = disp.get("/repair-orders")
        js_st, ro_js = disp.get("/static/js/pages/repair_orders.js")
        wo_no = f"WO-DD12-PAGES-{TS}"
        wo_create_st, wo_resp = disp.post_json("/api/work-orders", {
            "ship_id": 2, "wo_no": wo_no, "defect_id": did, "trade": "船体",
            "scope_text": "五页12切口验收：临界伴生缺陷换板补强"})
        wo = wo_resp.get("item", {}) if isinstance(wo_resp, dict) else {}
        wo_id = wo.get("id")
        wo_list_st, wolist = disp.get("/api/work-orders?ship_id=2")
        wo_row = next((w for w in wolist.get("items", []) if w.get("wo_no") == wo_no), None)
        cuts.add("C07", "缺陷确认后修复工单页可见且工单挂接正式伴生缺陷",
                 cfm_st == 200 and conf.get("item", {}).get("status") == "已确认"
                 and pg_st == 200 and "data-table" in ro_html and js_st == 200
                 and wo_create_st == 201 and wo.get("defect_id") == did
                 and wo_list_st == 200 and wo_row is not None and wo_row.get("defect_id") == did,
                 f"confirm={conf.get('item',{}).get('status')} wo_create={wo_create_st} wo_id={wo_id} list={wo_list_st}")

        # C08 看板改读旁路指纹集 + 对账 -12
        st, dash = disp.get("/api/dashboard")
        fps = dash.get("warning_fingerprints", []) if isinstance(dash, dict) else []
        fp_keys = {f.get("gate_key") for f in fps}
        gr = dash.get("crit_gate_reconcile", {})
        cuts.add("C08", "看板改读预警旁路指纹集；边表↔主表对账-12口径正确",
                 st == 200 and {FIELD_KEY, CHAIN_KEY} <= fp_keys
                 and gr.get("cut_id") == "dd-f12" and gr.get("bone_signature") == gate.BONE_SIGNATURE
                 and gr.get("ok") is False and gr.get("breach_count", 0) >= 1,
                 f"fingerprints={len(fps)} reconcile={json.dumps(gr, ensure_ascii=False)}")
        print(f"       对账-12：checked={rec.get('checked')} paired={rec.get('paired')} "
              f"breach={rec.get('breach_count')} ok={rec.get('ok')}")

        # C09 适航证签发，但不得单点救红
        st_cp, cert_html = disp.get("/seaworth-cert")
        dr_no = f"SWC-DD12-P-{TS}-DR"
        fm_no = f"SWC-DD12-P-{TS}-FM"
        st, draft = disp.post_json("/api/certificates/draft",
                                   {"ship_id": 2, "cert_no": dr_no, "remarks": "12切口验收"})
        draft_id = (draft.get("item") or {}).get("id")
        st, formal = disp.post_json(f"/api/certificates/draft/{draft_id}/issue",
                                      {"cert_no": fm_no})
        st, rec_after_cert = disp.get("/api/crit-gate/reconcile")
        cuts.add("C09", "适航放行证草案→正式签发成功；签发不清除伴生闸红口（禁单点救齐三红）",
                 st_cp == 200 and "适航放行证" in cert_html
                 and st == 200 and formal.get("item", {}).get("status") == "正式"
                 and FIELD_KEY in rec_after_cert.get("breach_keys", [])
                 and rec_after_cert.get("ok") is False,
                 f"cert={formal.get('item',{}).get('cert_no')}/{formal.get('item',{}).get('status')} "
                 f"breach_after_cert={rec_after_cert.get('breach_count')}")

        # C10 工单闭环
        close_st, closed = disp.post_json(f"/api/work-orders/{wo_id}/close", {})
        wo_list2_st, wolist2 = disp.get("/api/work-orders?ship_id=2")
        wo_closed = next((w for w in wolist2.get("items", []) if w.get("wo_no") == wo_no), None)
        cuts.add("C10", "修复工单关闭闭环",
                 close_st == 200 and closed.get("item", {}).get("status") == "已关闭"
                 and wo_list2_st == 200 and wo_closed is not None
                 and wo_closed.get("status") == "已关闭",
                 f"close={close_st} status={closed.get('item',{}).get('status')}")

        # C11 出坞贯验：checklist 全 true → 通过放行 → 船已出坞
        survey_page_st, survey_html = disp.get("/exit-survey")
        survey_no = f"EX-DD12-P-{TS}"
        survey_create_st, survey = disp.post_json("/api/surveys", {"ship_id": 2, "survey_no": survey_no})
        survey_item = survey.get("item", {}) if isinstance(survey, dict) else {}
        sid = survey_item.get("id")
        checklist = json.loads(survey_item.get("checklist_json") or "{}")
        complete_st, done = disp.post_json(f"/api/surveys/{sid}/complete", {})
        done_item = done.get("item", {}) if isinstance(done, dict) else {}
        ship_st, ship2 = disp.get("/api/ships/2")
        cuts.add("C11", "出坞贯验五页收束：清单全过→通过放行→船舶已出坞",
                 survey_page_st == 200 and "出坞贯验" in survey_html
                 and survey_create_st == 201 and complete_st == 200 and ship_st == 200
                 and all(checklist.values()) and done_item.get("result") == "通过"
                 and done_item.get("gate_clearance") == "已放行"
                 and isinstance(ship2, dict) and ship2.get("dock_status") == "已出坞",
                 f"create={survey_create_st} complete={complete_st} checklist={checklist} "
                 f"result={done_item.get('result')} gate={done_item.get('gate_clearance')} "
                 f"ship={ship2.get('dock_status')}")

        # C12 只读轨 403 + 静态资源 + 签名
        st_ob, _ = obs.post_json("/api/thickness", chain_body)
        st_ob_get, ob_ov = obs.get("/api/crit-gate/overview")
        st_css, css = disp.get("/static/css/drydock.css")
        st_common, common_js = disp.get("/static/js/common.js")
        cuts.add("C12", "观察账号只读403/可读；静态卡片资源就位；骨签随API发布",
                 st_ob == 403 and st_ob_get == 200 and isinstance(ob_ov, dict)
                 and ob_ov.get("bone_signature") == gate.BONE_SIGNATURE
                 and st_css == 200 and ".dd12-gate-card" in css
                 and st_common == 200 and "renderGateCards" in common_js,
                 f"observer_write={st_ob} observer_read={st_ob_get} css={st_css} common={st_common}")

    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
        log_fh.close()

    print("\n" + "=" * 78)
    print(f"12 切口核验收尾：{cuts.passed}/12 PASS")
    for row in cuts.rows:
        if not row["ok"]:
            print(f"  未过：{row['cid']} {row['name']} —— {row['detail']}")
    report = {
        "script": "verify_dd_f12_pages", "bone_signature": gate.BONE_SIGNATURE,
        "tail_signature": gate.TAIL_SIGNATURE, "base": BASE, "data_dir": str(DATA_DIR),
        "passed": cuts.passed, "total": 12, "all_ok": cuts.passed == 12, "cuts": cuts.rows,
    }
    try:
        Path("/tmp/verify_dd_f12_pages_report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass
    if cuts.passed == 12:
        print("五页链路 测厚→缺陷分级→修复工单→适航放行证→出坞贯验 12 切口全过。")
        print(f"尾签：{gate.TAIL_SIGNATURE}")
        return 0
    print("存在未过切口，详见 /tmp/dd_f12_uvicorn_verify.log 与报告。")
    print(f"尾签：{gate.TAIL_SIGNATURE}")
    return 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        print("uvicorn 日志尾部：")
        try:
            print(Path("/tmp/dd_f12_uvicorn_verify.log").read_text(errors="replace")[-3000:])
        except OSError:
            pass
        print(f"尾签：drydock-12")
        raise SystemExit(2)
