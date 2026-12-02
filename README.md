# cc-drydock-lab · 坞检台

**领域**：其他垂类 · 其他（船舶坞修适航）  
**题号前缀**：`drydock-*`  
**端口**：12920  
**栈**：Starlette + Uvicorn + SQLite；多 HTML 真翻页 + 左侧钢蓝导航轨

## 主链（中文 UI）

船名册 → 进坞申请 → 船体测厚 → 缺陷分级 → 修复工单 → 适航放行证（草案/正式，正式签发作废草案）→ 扣留匣 → 出坞贯验

## 账号

| 用户名 | 密码 | 权限 |
|--------|------|------|
| dispatcher | drydock | 写库 |
| observer | drydock | 只读 |

## 启动

```powershell
cd claude-workspace/cc-drydock-lab
docker compose up -d --build
```

登录：http://127.0.0.1:12920/login

## 自检

```powershell
cd claude-workspace/scripts
python _baseline_thickness.py cc-drydock-lab
python _smoke_lab_access.py --dir ../cc-drydock-lab
```

## 外部设备占位

- `GET/POST /api/stubs/ultrasonic-gauge` → 501
- `GET/POST /api/stubs/dock-gate-plc` → 501

## 目录

- `backend/` Starlette 路由、services、seed、db
- `frontend/` 多页 HTML + `js/pages/*.js`
- `tests/` 主链与 seed 单测

## drydock-12 · 临界测厚伴生缺陷闸

**骨签**：`drydock-12-临界测厚伴生缺陷闸`　**尾签**：`drydock-12`　**切口**：`dd-f12`

现场补记 12 的红态：远航十八（IMO `9456677`，种子船 id=2）临界样条（9.8mm < 最小允许 10.0mm）只亮灯、`defect_grades` 缺陷表为空，预警条顶替不了分级详情。

工程形态（双轨）：

- **主轨**：`dd12_crit_gate_snapshots` 坞检快照表以 `gate_key` UNIQUE 钉死闸键，临界入账在单事务（`BEGIN IMMEDIATE` + 进程 RLock）内同刻写入「测厚读数 + 闸快照 + 正式伴生缺陷行 + 已对账指纹」；同闸键回刷返回 409 `gate_key_reflush_rejected`（8 席风暴仅 1 单接受）。
- **被选边**：分级详情只跟正式集合 `defect_grades`（快照 `companion_defect_id` → 真实缺陷行且 `linked_reading_id` 对得上）；缺陷分级页卡片仅渲染有 `companion` 的闸卡。
- **旁轨**：`dd12_crit_shadow_ledger` 适航旁路账册持有 `FP12-<sha256[:16]>` 预警指纹（`reconciled` 标记），仅灯无行影永不等于已建档；看板 `/api/dashboard` 与 `/api/crit-gate/fingerprints` 改读此指纹集。
- **同窗卡片**：`/api/crit-gate/overview` 一卡合并样条值（测区/舷侧/读数/最小允许/判定/时间）与伴生缺陷详情（码/分级/状态/描述/位置）及旁影指纹；测厚页与缺陷分级页均可见。
- **对账 -12**：`GET /api/crit-gate/reconcile`（`services.crit_gate.reconcile_companions`）做边表↔主表伴生对账，`ok=false` + `breach_keys` 持续暴露仅灯红口；适航放行证签发不触碰闸，禁止单点救齐三红。

验收命令（均从 `/workspace` 运行，各自使用独立临时 `DRYDOCK_DATA`）：

```bash
# 红→绿三源单测（失败测甲 hull_thickness / 失败测乙 defect_triage / 争用 repair_ticket /  Cert 禁救）
python3 tests/test_dd_f12_a.py          # Ran 6 tests … OK
python3 -m unittest discover -s tests  # 10 tests OK（含主链、seed）

# 挂伴生夹具打出「临界只亮灯无缺陷行」红态（探针 exit=1 即红态如预期）
python3 tests/dd_f12_fixture.py

# 双席争用脚本 race_dd_crit_def_12（Barrier 双席 + 8 席拒回刷风暴 + 对账-12）
python3 scripts/race_dd_crit_def_12.py  # 19/19 PASS，报告 /tmp/race_dd_crit_def_12_report.json

# 五页链路 12 切口黑盒 HTTP 验收（测厚→缺陷分级→修复工单→适航放行证→出坞贯验）
python3 scripts/verify_dd_f12_pages.py  # 12/12 PASS，报告 /tmp/verify_dd_f12_pages_report.json
```

关键新增/改动：`backend/services/crit_gate.py`（主能力）、`backend/db.py`（两张 dd12 表）、`backend/routes/api.py`（闸 API + 409 分支 + 看板指纹集）、`backend/services/hull_thickness.py`（临界改走伴生闸）、`frontend/js/common.js` + `css/drydock.css` + `hull_thickness.html/js` + `defect_grading.html/js`（同窗卡片与指纹集）。