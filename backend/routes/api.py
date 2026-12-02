"""JSON API for 坞检台 main chain."""
from __future__ import annotations

import json
from typing import Any, Callable

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from auth import audit_actor, require_write
from services import crit_gate
from services.defect_triage import confirm_defect, grade_defect, list_defects
from services.detention_box import list_vault_items, place_in_vault, release_vault_item
from services.dock_intake import advance_application, create_application, list_applications
from services.exit_survey import complete_survey, create_survey, list_surveys
from services.hull_thickness import list_readings, record_reading, thickness_alert_board
from services.repair_ticket import close_work_order, list_work_orders, open_work_order
from services.seaworth_cert import create_draft, issue_formal_from_draft, list_certificates
from services.ship_registry import create_ship, get_ship, list_ships, ship_summary, update_ship_status


async def _parse_json(request: Request) -> dict[str, Any]:
    try:
        body = await request.body()
        if not body:
            return {}
        return json.loads(body.decode("utf-8"))
    except json.JSONDecodeError:
        return {}


async def _write_guard(request: Request) -> JSONResponse | None:
    return require_write(request)


async def ships_list(request: Request) -> JSONResponse:
    status = request.query_params.get("status")
    return JSONResponse({"items": list_ships(status)})


async def ships_detail(request: Request) -> JSONResponse:
    ship_id = int(request.path_params["ship_id"])
    row = get_ship(ship_id)
    if not row:
        return JSONResponse({"error": "未找到"}, status_code=404)
    return JSONResponse(row)


async def ships_create(request: Request) -> JSONResponse:
    denied = await _write_guard(request)
    if denied:
        return denied
    payload = await _parse_json(request)
    row = create_ship(payload, audit_actor(request))
    return JSONResponse({"ok": True, "item": row}, status_code=201)


async def ships_status(request: Request) -> JSONResponse:
    denied = await _write_guard(request)
    if denied:
        return denied
    ship_id = int(request.path_params["ship_id"])
    payload = await _parse_json(request)
    row = update_ship_status(ship_id, payload.get("dock_status", ""), audit_actor(request))
    return JSONResponse({"ok": True, "item": row})


async def dock_list(request: Request) -> JSONResponse:
    ship_id = request.query_params.get("ship_id")
    sid = int(ship_id) if ship_id else None
    return JSONResponse({"items": list_applications(sid)})


async def dock_create(request: Request) -> JSONResponse:
    denied = await _write_guard(request)
    if denied:
        return denied
    payload = await _parse_json(request)
    try:
        row = create_application(payload, audit_actor(request))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse({"ok": True, "item": row}, status_code=201)


async def dock_advance(request: Request) -> JSONResponse:
    denied = await _write_guard(request)
    if denied:
        return denied
    app_id = int(request.path_params["app_id"])
    payload = await _parse_json(request)
    row = advance_application(app_id, payload.get("status", ""), audit_actor(request))
    return JSONResponse({"ok": True, "item": row})


async def thickness_list(request: Request) -> JSONResponse:
    ship_id = request.query_params.get("ship_id")
    sid = int(ship_id) if ship_id else None
    return JSONResponse({"items": list_readings(sid), "alerts": thickness_alert_board()})


async def thickness_create(request: Request) -> JSONResponse:
    denied = await _write_guard(request)
    if denied:
        return denied
    payload = await _parse_json(request)
    try:
        row = record_reading(payload, audit_actor(request))
    except crit_gate.GateKeyRejected as exc:
        # 闸键已写入坞检快照表：拒回刷，409 且不覆盖任何既有预警/伴生行。
        return JSONResponse({"ok": False, "error": str(exc),
                             "code": "gate_key_reflush_rejected"}, status_code=409)
    except crit_gate.GateError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    return JSONResponse({"ok": True, "item": row}, status_code=201)


async def defects_list(request: Request) -> JSONResponse:
    ship_id = request.query_params.get("ship_id")
    sid = int(ship_id) if ship_id else None
    return JSONResponse({"items": list_defects(sid)})


async def defects_create(request: Request) -> JSONResponse:
    denied = await _write_guard(request)
    if denied:
        return denied
    payload = await _parse_json(request)
    actor = audit_actor(request)
    # 带闸键的分级建档走伴生闸收敛：与临界样条同一闸键合并/补档，杜绝同刻双成。
    if payload.get("gate_key"):
        try:
            result = crit_gate.file_grading_for_gate(str(payload["gate_key"]), payload, actor)
        except crit_gate.GateKeyRejected as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=409)
        except crit_gate.GateError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        return JSONResponse(
            {"ok": True, "item": result["defect"], "mode": result["mode"],
             "gate": result["card"]},
            status_code=201,
        )
    try:
        row = grade_defect(payload, actor)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse({"ok": True, "item": row}, status_code=201)


async def defects_confirm(request: Request) -> JSONResponse:
    denied = await _write_guard(request)
    if denied:
        return denied
    defect_id = int(request.path_params["defect_id"])
    row = confirm_defect(defect_id, audit_actor(request))
    return JSONResponse({"ok": True, "item": row})


async def workorders_list(request: Request) -> JSONResponse:
    ship_id = request.query_params.get("ship_id")
    sid = int(ship_id) if ship_id else None
    return JSONResponse({"items": list_work_orders(sid)})


async def workorders_create(request: Request) -> JSONResponse:
    denied = await _write_guard(request)
    if denied:
        return denied
    payload = await _parse_json(request)
    row = open_work_order(payload, audit_actor(request))
    return JSONResponse({"ok": True, "item": row}, status_code=201)


async def workorders_close(request: Request) -> JSONResponse:
    denied = await _write_guard(request)
    if denied:
        return denied
    wo_id = int(request.path_params["wo_id"])
    row = close_work_order(wo_id, audit_actor(request))
    return JSONResponse({"ok": True, "item": row})


async def certs_list(request: Request) -> JSONResponse:
    ship_id = request.query_params.get("ship_id")
    sid = int(ship_id) if ship_id else None
    return JSONResponse({"items": list_certificates(sid)})


async def certs_draft(request: Request) -> JSONResponse:
    denied = await _write_guard(request)
    if denied:
        return denied
    payload = await _parse_json(request)
    row = create_draft(payload, audit_actor(request))
    return JSONResponse({"ok": True, "item": row}, status_code=201)


async def certs_issue(request: Request) -> JSONResponse:
    denied = await _write_guard(request)
    if denied:
        return denied
    draft_id = int(request.path_params["draft_id"])
    payload = await _parse_json(request)
    try:
        row = issue_formal_from_draft(draft_id, payload.get("cert_no", ""), audit_actor(request))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse({"ok": True, "item": row})


async def vault_list(request: Request) -> JSONResponse:
    ship_id = request.query_params.get("ship_id")
    sid = int(ship_id) if ship_id else None
    return JSONResponse({"items": list_vault_items(sid)})


async def vault_place(request: Request) -> JSONResponse:
    denied = await _write_guard(request)
    if denied:
        return denied
    payload = await _parse_json(request)
    row = place_in_vault(payload, audit_actor(request))
    return JSONResponse({"ok": True, "item": row}, status_code=201)


async def vault_release(request: Request) -> JSONResponse:
    denied = await _write_guard(request)
    if denied:
        return denied
    vault_id = int(request.path_params["vault_id"])
    row = release_vault_item(vault_id, audit_actor(request))
    return JSONResponse({"ok": True, "item": row})


async def survey_list(request: Request) -> JSONResponse:
    ship_id = request.query_params.get("ship_id")
    sid = int(ship_id) if ship_id else None
    return JSONResponse({"items": list_surveys(sid)})


async def survey_create(request: Request) -> JSONResponse:
    denied = await _write_guard(request)
    if denied:
        return denied
    payload = await _parse_json(request)
    row = create_survey(payload, audit_actor(request))
    return JSONResponse({"ok": True, "item": row}, status_code=201)


async def survey_complete(request: Request) -> JSONResponse:
    denied = await _write_guard(request)
    if denied:
        return denied
    survey_id = int(request.path_params["survey_id"])
    try:
        row = complete_survey(survey_id, audit_actor(request))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse({"ok": True, "item": row})


async def dashboard(request: Request) -> JSONResponse:
    # drydock-12：看板预警改读「预警旁路指纹集」（适航旁路账册边表）。
    fingerprints = crit_gate.fingerprint_board()
    reconcile = crit_gate.reconcile_companions()
    return JSONResponse(
        {
            "ship_status_breakdown": ship_summary(),
            "thickness_alerts": thickness_alert_board(),
            "warning_fingerprints": fingerprints,
            "crit_gate_reconcile": {
                "cut_id": reconcile["cut_id"],
                "bone_signature": reconcile["bone_signature"],
                "tail_signature": reconcile["tail_signature"],
                "checked": reconcile["checked"],
                "paired": reconcile["paired"],
                "breach_count": reconcile["breach_count"],
                "ok": reconcile["ok"],
            },
        }
    )


async def crit_gate_overview(request: Request) -> JSONResponse:
    ship_id = request.query_params.get("ship_id")
    sid = int(ship_id) if ship_id else None
    breach_only = request.query_params.get("breach_only") in ("1", "true", "yes")
    cards = crit_gate.list_gate_cards(sid, breach_only=breach_only)
    reconcile = crit_gate.reconcile_companions()
    return JSONResponse(
        {
            "items": cards,
            "summary": {
                "total": len(cards),
                "green": sum(1 for c in cards if c["green"]),
                "breach": sum(1 for c in cards if not c["green"]),
            },
            "reconcile": {
                "cut_id": reconcile["cut_id"],
                "bone_signature": reconcile["bone_signature"],
                "tail_signature": reconcile["tail_signature"],
                "checked": reconcile["checked"],
                "paired": reconcile["paired"],
                "breach_count": reconcile["breach_count"],
                "breach_keys": reconcile["breach_keys"],
                "ok": reconcile["ok"],
                "note": reconcile["note"],
            },
            "bone_signature": crit_gate.BONE_SIGNATURE,
            "tail_signature": crit_gate.TAIL_SIGNATURE,
        }
    )


async def crit_gate_reconcile(request: Request) -> JSONResponse:
    return JSONResponse(crit_gate.reconcile_companions())


async def crit_gate_fingerprints(request: Request) -> JSONResponse:
    ship_id = request.query_params.get("ship_id")
    sid = int(ship_id) if ship_id else None
    unreconciled = request.query_params.get("unreconciled_only") in ("1", "true", "yes")
    return JSONResponse({"items": crit_gate.fingerprint_board(sid, unreconciled)})


api_routes = [
    Route("/api/dashboard", dashboard, methods=["GET"]),
    Route("/api/crit-gate/overview", crit_gate_overview, methods=["GET"]),
    Route("/api/crit-gate/reconcile", crit_gate_reconcile, methods=["GET"]),
    Route("/api/crit-gate/fingerprints", crit_gate_fingerprints, methods=["GET"]),
    Route("/api/ships", ships_list, methods=["GET"]),
    Route("/api/ships", ships_create, methods=["POST"]),
    Route("/api/ships/{ship_id:int}", ships_detail, methods=["GET"]),
    Route("/api/ships/{ship_id:int}/status", ships_status, methods=["POST"]),
    Route("/api/dock-applications", dock_list, methods=["GET"]),
    Route("/api/dock-applications", dock_create, methods=["POST"]),
    Route("/api/dock-applications/{app_id:int}/advance", dock_advance, methods=["POST"]),
    Route("/api/thickness", thickness_list, methods=["GET"]),
    Route("/api/thickness", thickness_create, methods=["POST"]),
    Route("/api/defects", defects_list, methods=["GET"]),
    Route("/api/defects", defects_create, methods=["POST"]),
    Route("/api/defects/{defect_id:int}/confirm", defects_confirm, methods=["POST"]),
    Route("/api/work-orders", workorders_list, methods=["GET"]),
    Route("/api/work-orders", workorders_create, methods=["POST"]),
    Route("/api/work-orders/{wo_id:int}/close", workorders_close, methods=["POST"]),
    Route("/api/certificates", certs_list, methods=["GET"]),
    Route("/api/certificates/draft", certs_draft, methods=["POST"]),
    Route("/api/certificates/draft/{draft_id:int}/issue", certs_issue, methods=["POST"]),
    Route("/api/vault", vault_list, methods=["GET"]),
    Route("/api/vault", vault_place, methods=["POST"]),
    Route("/api/vault/{vault_id:int}/release", vault_release, methods=["POST"]),
    Route("/api/surveys", survey_list, methods=["GET"]),
    Route("/api/surveys", survey_create, methods=["POST"]),
    Route("/api/surveys/{survey_id:int}/complete", survey_complete, methods=["POST"]),
]