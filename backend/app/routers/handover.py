"""处置交接包接口：导出待跟进河段、领取、重开、补报、分开核销和事件回执。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse

from app.schemas import ActionResult
from app.services import handover
from app.services.handover import HandoverError

router = APIRouter(prefix="/api/handover", tags=["处置交接包"])


def _ok(payload: dict[str, Any], message: str = "") -> dict[str, Any]:
    return {"ok": True, "message": message, **payload}


def _fail(error: HandoverError) -> ActionResult:
    return ActionResult(ok=False, message=error.message, entry=error.data or None)


def _handle(func, *args, **kwargs) -> dict[str, Any]:
    try:
        return func(*args, **kwargs)
    except HandoverError as error:
        raise HTTPException(status_code=409, detail={"message": error.message, **(error.data or {})})


@router.get("")
def list_packages() -> dict[str, Any]:
    packages = handover.list_packages()
    return {"items": packages, "total": len(packages)}


@router.post("/packages")
def create_package(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        event_id = payload.get("event_id")
        event_no = payload.get("event_no") or payload.get("event编号")
        exporter = str(payload.get("exporter") or "")
        if event_id or event_no:
            packages = [handover.create_package(event_id=event_id, event_no=event_no, exporter=exporter)]
        else:
            # 未指定事件时，把所有仍有待跟进河段的事件分别导出成交接包。
            packages = []
            for event in handover.pending_events():
                packages.append(handover.create_package(event_id=event.get("id"), exporter=exporter))
            if not packages:
                raise HandoverError("当前没有待跟进河段，无需生成交接包")
    except HandoverError as error:
        raise HTTPException(status_code=400, detail=error.message)
    names = "、".join(package["包号"] for package in packages)
    return {
        "ok": True,
        "message": f"已导出处置交接包 {names}",
        "package": packages[0],
        "packages": packages,
    }


@router.get("/packages/{package_no}/export")
def export_package(package_no: str) -> StreamingResponse:
    import csv
    import io

    package = _handle(handover.get_package, package_no)
    if package is None:
        raise HTTPException(status_code=404, detail=f"交接包 {package_no} 不存在")
    output = io.StringIO()
    output.write("﻿")
    writer = csv.writer(output, lineterminator="\n")
    header = ["包号", "事件编号", "河段", "处置编号", "处置状态", "处置范围", "补件要求",
              "实际走向", "事实结论", "凭据性质", "可领取", "处置核销", "补件核销"]
    writer.writerow(header)
    for segment in package.get("河段", []):
        row = [
            package.get("包号"), package.get("事件编号"), segment.get("河段"),
            segment.get("处置编号"), segment.get("处置状态"), segment.get("处置范围"),
            segment.get("补件要求"), segment.get("实际走向"), segment.get("事实结论"),
            segment.get("凭据性质"), "是" if segment.get("可领取") else "否",
            segment.get("处置核销"), segment.get("补件核销"),
        ]
        writer.writerow([
            "'" + str(value) if str(value or "").startswith(("=", "+", "-", "@")) else value
            for value in row
        ])
    claims = package.get("领取", [])
    if claims:
        writer.writerow([])
        writer.writerow(["凭据号", "河段", "领取人", "渠道", "领取时间", "状态", "调查单号"])
        for claim in claims:
            writer.writerow([
                claim.get("凭据号"), claim.get("河段"), claim.get("领取人"),
                claim.get("渠道"), claim.get("领取时间"), claim.get("状态"),
                claim.get("调查单号"),
            ])
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="handover-{package_no}.csv"'},
    )


@router.get("/packages/{package_no}")
def get_package(package_no: str) -> dict[str, Any]:
    package = handover.get_package(package_no)
    if package is None:
        raise HTTPException(status_code=404, detail=f"交接包 {package_no} 不存在")
    return {"package": package}


@router.post("/packages/{package_no}/claims")
def claim_segment(package_no: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        result = handover.claim_segment(
            package_no,
            segment=str(payload.get("segment") or payload.get("河段") or ""),
            claimant=str(payload.get("claimant") or payload.get("领取人") or ""),
            channel=str(payload.get("channel") or payload.get("渠道") or "线下"),
            disposal_no=str(payload.get("disposal_no") or payload.get("处置编号") or ""),
            remark=str(payload.get("remark") or ""),
        )
    except HandoverError as error:
        return _fail(error).model_dump()
    return _ok(result, f"{result['claim']['河段']}已签发调查交接凭据 {result['claim']['凭据号']}")


@router.get("/packages/{package_no}/claims")
def list_claims(package_no: str, segment: str = Query(default="")) -> dict[str, Any]:
    package = handover.get_package(package_no)
    if package is None:
        raise HTTPException(status_code=404, detail=f"交接包 {package_no} 不存在")
    claims = package.get("领取", [])
    if segment:
        claims = [claim for claim in claims if claim.get("河段") == segment]
    return {"items": claims, "total": len(claims)}


@router.post("/packages/{package_no}/reopen")
def reopen_claim(package_no: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        result = handover.reopen_claim(
            package_no,
            claim_no=str(payload.get("claim_no") or payload.get("凭据号") or ""),
            segment=str(payload.get("segment") or payload.get("河段") or ""),
        )
    except HandoverError as error:
        return _fail(error).model_dump()
    return _ok(result, result["message"])


@router.post("/packages/{package_no}/supplements")
def receive_supplement(package_no: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        result = handover.receive_supplement(
            package_no,
            str(payload.get("claim_no") or payload.get("凭据号") or ""),
            disposal_no=str(payload.get("disposal_no") or payload.get("处置编号") or ""),
            content=str(payload.get("content") or payload.get("补件内容") or ""),
            reporter=str(payload.get("reporter") or payload.get("补报人") or ""),
        )
    except HandoverError as error:
        return _fail(error).model_dump()
    return _ok(result, f"{result['claim']['河段']}原现场补报已接收")


@router.post("/packages/{package_no}/verify-disposed")
def verify_disposed(package_no: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        result = handover.verify_disposed(
            package_no,
            str(payload.get("claim_no") or payload.get("凭据号") or ""),
            disposal_no=str(payload.get("disposal_no") or payload.get("处置编号") or ""),
            note=str(payload.get("note") or ""),
        )
    except HandoverError as error:
        return _fail(error).model_dump()
    return _ok(result, f"{result['claim']['河段']}已处置范围已核销")


@router.post("/packages/{package_no}/verify-supplement")
def verify_supplement(package_no: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        result = handover.verify_supplement(
            package_no,
            str(payload.get("claim_no") or payload.get("凭据号") or ""),
            disposal_no=str(payload.get("disposal_no") or payload.get("处置编号") or ""),
            note=str(payload.get("note") or ""),
        )
    except HandoverError as error:
        return _fail(error).model_dump()
    return _ok(result, f"{result['claim']['河段']}补件已核销")


@router.get("/claims/{claim_no}")
def seek_claim(claim_no: str, package_no: str = Query(default="")) -> dict[str, Any]:
    try:
        package, claim = handover.seek_claim(claim_no=claim_no, package_no=package_no)
    except HandoverError as error:
        raise HTTPException(status_code=404, detail=error.message)
    return {"package": package, "claim": claim}


@router.get("/events/{event_id}/receipt")
def event_receipt(event_id: int) -> dict[str, Any]:
    try:
        return handover.event_receipt(event_id=event_id)
    except HandoverError as error:
        raise HTTPException(status_code=404, detail=error.message)
