"""分河段处置交接包：线下下载、线上签收、单凭据签发与分开核销。

业务约束：
- 一次导出只把“仍待跟进”的河段作为可领取范围；同包中已处置河段只作为历史凭据。
- 每个河段只能存在一份“当前”调查交接凭据，线下旧班与线上接班人同时领取时以先提交者为准。
- 领取范围、原处置编号、补件回执都落在包上，凭据可从原包号追溯到真实去向。
- 已处置范围核销与补件核销是两步，互不替代；两者都完成该河段才算“已办”。
- 所有写操作在一个 SQLite 写事务内同时更新交接包、污染事件和流域调查，避免并发窗口各签发一份。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.store import store

MODULE = "handover_package"
INTERNAL_MODULES = {MODULE}

DISPOSED_STATES = ("已处置",)
DONE_STATES = ("已办", "已办结")
PENDING_STATES = ("待跟进", "需补充")


class HandoverError(Exception):
    """业务校验失败；消息会原样回给页面。"""

    def __init__(self, message: str, data: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        self.data = data or {}


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _rows(module: str) -> list[dict[str, Any]]:
    return store.rows(module)


def _next_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


# ---------------------------------------------------------------------------
# 污染事件上的分河段明细
# ---------------------------------------------------------------------------

def _derived_segment(event: dict[str, Any]) -> dict[str, Any]:
    """老事件没有分河段数据时，按事件现状生成一个整段凭据。"""
    event_no = str(event.get("事件编号") or f"POLL-{event.get('id')}")
    disposed = str(event.get("status")) in ("已控制", "已消除", "已结案")
    return {
        "河段": "全段",
        "处置编号": f"{event_no}-全段",
        "处置状态": "已处置" if disposed else "待跟进",
        "处置范围": str(event.get("污染范围") or "事件发生范围"),
        "补件要求": "" if disposed else "处置范围确认单",
        "实际走向": str(event.get("污染范围") or ""),
        "事实结论": str(event.get("处置措施") or ""),
        "处置核销": "已核销" if disposed else "待核销",
        "补件核销": "无需补件" if disposed else "待核销",
        "凭据性质": "历史凭据" if disposed else "当前凭据",
    }


def live_segments(event: dict[str, Any], *, materialize: bool = False) -> list[dict[str, Any]]:
    """取事件的分河段明细；materialize=True 时把派生明细写回事件。"""
    segments = event.get("河段明细")
    if isinstance(segments, list) and segments:
        return segments
    segments = [_derived_segment(event)]
    if materialize:
        event["河段明细"] = segments
    return segments


def _is_disposed(segment: dict[str, Any]) -> bool:
    return str(segment.get("处置状态")) in DISPOSED_STATES or str(segment.get("凭据性质")) == "历史凭据"


def _is_done(segment: dict[str, Any]) -> bool:
    return (
        str(segment.get("处置核销")) == "已核销"
        and str(segment.get("补件核销")) in ("已核销", "无需补件")
    )


def segment_done(segment: dict[str, Any]) -> bool:
    """分河段是否已办；供污染事件整段动作判断。"""
    return _is_done(segment)


def _segment_receipt(segment: dict[str, Any]) -> str:
    name = str(segment.get("河段") or "全段")
    if _is_done(segment):
        suffix = "（历史凭据）" if _is_disposed(segment) else ""
        return f"{name}：已办{suffix}"
    if str(segment.get("处置状态")) == "已领取":
        return f"{name}：待办（已领取）"
    return f"{name}：待办（{segment.get('处置状态') or '待跟进'}）"


def refresh_event(event: dict[str, Any]) -> None:
    """把分河段办理结果回写到污染事件，供事件列表直接展示。"""
    segments = live_segments(event, materialize=True)
    done = [str(seg.get("河段")) for seg in segments if _is_done(seg)]
    todo = [str(seg.get("河段")) for seg in segments if not _is_done(seg)]
    event["河段分项"] = "；".join(_segment_receipt(seg) for seg in segments)
    event["已办河段"] = "、".join(done) if done else "无"
    event["待办河段"] = "、".join(todo) if todo else "无"
    event["交接回执"] = f"已办：{'、'.join(done) if done else '无'}；待办：{'、'.join(todo) if todo else '无'}"
    event["pending"] = bool(todo)
    if "abnormal" not in event:
        event["abnormal"] = False


def decorate_event(event: dict[str, Any]) -> dict[str, Any]:
    """返回只读副本，并从交接包补上包号与回执信息。"""
    decorated = dict(event)
    segments = event.get("河段明细")
    if not isinstance(segments, list) or not segments:
        segments = [_derived_segment(event)]
    done = [str(seg.get("河段")) for seg in segments if _is_done(seg)]
    todo = [str(seg.get("河段")) for seg in segments if not _is_done(seg)]
    decorated["河段分项"] = "；".join(_segment_receipt(seg) for seg in segments)
    decorated["已办河段"] = "、".join(done) if done else "无"
    decorated["待办河段"] = "、".join(todo) if todo else "无"
    decorated["交接回执"] = f"已办：{'、'.join(done) if done else '无'}；待办：{'、'.join(todo) if todo else '无'}"
    decorated["河段领取"] = "；".join(
        f"{seg.get('河段')}：{seg.get('领取人')}（{seg.get('领取渠道')}，{seg.get('领取凭据')}）"
        for seg in segments
        if seg.get("领取凭据")
    )
    decorated.setdefault("交接包号", "")
    if not decorated["交接包号"]:
        packages = [pkg for pkg in _rows(MODULE) if pkg.get("事件编号") == event.get("事件编号")]
        if packages:
            decorated["交接包号"] = packages[-1]["包号"]
    return decorated


def _find_event(event_id: int | None = None, event_no: str | None = None) -> dict[str, Any] | None:
    rows = _rows("pollution_event")
    for row in rows:
        if event_id is not None and int(row.get("id", 0)) == int(event_id):
            return row
        if event_no and row.get("事件编号") == event_no:
            return row
    return None


def _event_segment(event: dict[str, Any], segment_name: str, *, materialize: bool = False) -> dict[str, Any] | None:
    return next(
        (seg for seg in live_segments(event, materialize=materialize) if seg.get("河段") == segment_name),
        None,
    )


# ---------------------------------------------------------------------------
# 交接包查询 / 导出
# ---------------------------------------------------------------------------

def list_packages() -> list[dict[str, Any]]:
    return list(_rows(MODULE))


def pending_events() -> list[dict[str, Any]]:
    """所有仍有待跟进河段的污染事件，按事件顺序列出。"""
    result = []
    for event in _rows("pollution_event"):
        segments = live_segments(event)
        if any(not _is_disposed(seg) and str(seg.get("处置状态")) not in DONE_STATES for seg in segments):
            result.append(event)
    return result


def get_package(package_no: str) -> dict[str, Any] | None:
    return next((pkg for pkg in _rows(MODULE) if pkg.get("包号") == package_no), None)


def _current_claim(event_no: str, segment_name: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """同一事件同一河段只能有一份当前调查交接凭据。"""
    for pkg in _rows(MODULE):
        if pkg.get("事件编号") != event_no:
            continue
        for claim in pkg.get("领取", []):
            if claim.get("河段") == segment_name and claim.get("状态") == "当前":
                return pkg, claim
    return None


def _claim_data(pkg: dict[str, Any], claim: dict[str, Any]) -> dict[str, Any]:
    return {"原包号": pkg.get("包号"), "事件编号": pkg.get("事件编号"), "凭据": dict(claim)}


def create_package(
    *,
    event_id: int | None = None,
    event_no: str | None = None,
    exporter: str = "",
) -> dict[str, Any]:
    """把事件里仍待跟进的河段导出成处置交接包。"""
    with store.edit_many(MODULE, "pollution_event"):
        event = _find_event(event_id, event_no)
        if event is None:
            raise HandoverError("污染事件不存在或已归档")
        segments = live_segments(event, materialize=True)
        claimable = [
            seg for seg in segments
            if not _is_disposed(seg) and str(seg.get("处置状态")) not in DONE_STATES
        ]
        if not claimable:
            raise HandoverError("该事件没有待跟进河段，无需生成交接包")
        packages = _rows(MODULE)
        event_no_text = str(event.get("事件编号") or f"POLL-{event.get('id')}")
        version = 1 + sum(1 for pkg in packages if pkg.get("事件编号") == event_no_text)
        package_no = f"HJ-{event_no_text.replace('POLL-', '')}-{version:02d}"
        if any(pkg.get("包号") == package_no for pkg in packages):
            raise HandoverError(f"交接包号 {package_no} 已存在，请重试")

        snapshot: list[dict[str, Any]] = []
        for segment in segments:
            item = {
                "河段": segment.get("河段", "全段"),
                "处置编号": segment.get("处置编号", ""),
                "处置状态": segment.get("处置状态", "待跟进"),
                "处置范围": segment.get("处置范围", ""),
                "补件要求": segment.get("补件要求", segment.get("补件", "")),
                "实际走向": segment.get("实际走向", ""),
                "事实结论": segment.get("事实结论", ""),
                "处置核销": segment.get("处置核销", "待核销"),
                "补件核销": segment.get("补件核销", "待核销"),
            }
            disposed = _is_disposed(segment)
            item["凭据性质"] = "历史凭据" if disposed else "当前凭据"
            existing = _current_claim(event_no_text, str(item["河段"]))
            item["可领取"] = not disposed and existing is None and str(segment.get("处置状态")) not in DONE_STATES
            if existing:
                item["当前凭据"] = existing[1].get("凭据号", "")
                item["当前领取人"] = existing[1].get("领取人", "")
            snapshot.append(item)

        package = {
            "id": _next_id(packages),
            "包号": package_no,
            "事件ID": event.get("id"),
            "事件编号": event_no_text,
            "发生河段": event.get("发生河段", ""),
            "导出人": exporter or event.get("记录人", ""),
            "导出时间": now_text(),
            "状态": "待领取",
            "河段": snapshot,
            "领取": [],
            "补件回执": [],
        }
        packages.append(package)
        event["交接包号"] = package_no
        refresh_event(event)
    return package


# ---------------------------------------------------------------------------
# 领取 / 重新打开 / 补报 / 分开核销
# ---------------------------------------------------------------------------

def _claim_or_raise(package_no: str, claim_no: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    pkg = get_package(package_no)
    if pkg is None:
        raise HandoverError(f"交接包 {package_no} 不存在，无法核对原包号")
    claim = next((c for c in pkg.get("领取", []) if c.get("凭据号") == claim_no), None)
    if claim is None:
        raise HandoverError(f"凭据 {claim_no} 不属于交接包 {package_no}")
    event = _find_event(event_no=pkg.get("事件编号"))
    if event is None:
        raise HandoverError("交接包对应的事件不存在或已归档")
    return pkg, claim, event


def _package_segment(pkg: dict[str, Any], segment_name: str) -> dict[str, Any] | None:
    return next((seg for seg in pkg.get("河段", []) if seg.get("河段") == segment_name), None)


def _mark_segment(
    event: dict[str, Any],
    pkg: dict[str, Any],
    segment_name: str,
    **values: Any,
) -> dict[str, Any]:
    segment = _event_segment(event, segment_name, materialize=True)
    if segment is None:
        raise HandoverError(f"事件分河段明细缺少「{segment_name}」")
    segment.update(values)
    snapshot = _package_segment(pkg, segment_name)
    if snapshot is not None:
        snapshot.update({key: value for key, value in values.items() if key in snapshot})
    return segment


def claim_segment(
    package_no: str,
    *,
    segment: str,
    claimant: str,
    channel: str = "线下",
    disposal_no: str = "",
    remark: str = "",
) -> dict[str, Any]:
    """签发当前调查交接凭据；同一河段后到者只能看到先到者的凭据。"""
    with store.edit_many(MODULE, "pollution_event"):
        pkg = get_package(package_no)
        if pkg is None:
            raise HandoverError(f"交接包 {package_no} 不存在，无法领取")
        snapshot = _package_segment(pkg, segment)
        if snapshot is None:
            raise HandoverError(f"河段「{segment}」不在交接包 {package_no} 的领取范围")
        if not snapshot.get("可领取", True):
            if str(snapshot.get("凭据性质")) == "历史凭据":
                raise HandoverError(f"{segment}已处置，只能作为交接包的历史凭据，不能重新领取")
            existing = _current_claim(str(pkg.get("事件编号")), segment)
            if existing:
                raise HandoverError(
                    f"{segment}只能签发一份当前调查交接凭据；已由{existing[1].get('领取人')}"
                    f"（{existing[1].get('渠道')}）领取，凭据 {existing[1].get('凭据号')}，"
                    f"原包号 {existing[0].get('包号')}",
                    _claim_data(existing[0], existing[1]),
                )
            # 旧包里的北段已被撤销或仍在办理：以事件当前明细为准重新开放。
            event = _find_event(event_no=pkg.get("事件编号"))
            live = _event_segment(event, segment, materialize=True) if event else None
            if live is None or _is_disposed(live) or str(live.get("处置状态")) in DONE_STATES:
                raise HandoverError(f"{segment}当前不可领取")
        if disposal_no and disposal_no != str(snapshot.get("处置编号")):
            raise HandoverError(f"原处置编号不符：交接包登记为 {snapshot.get('处置编号')}")
        if not claimant.strip():
            raise HandoverError("缺少领取人，无法签发调查交接凭据")

        event = _find_event(event_no=pkg.get("事件编号"))
        if event is None:
            raise HandoverError("交接包对应的事件不存在或已归档")
        live = _event_segment(event, segment, materialize=True)
        if live is None:
            raise HandoverError(f"事件分河段明细缺少「{segment}」")
        if _is_disposed(live):
            raise HandoverError(f"{segment}已处置，只能作为交接包的历史凭据，不能重新领取")
        existing = _current_claim(str(pkg.get("事件编号")), segment)
        if existing:
            raise HandoverError(
                f"{segment}只能签发一份当前调查交接凭据；已由{existing[1].get('领取人')}"
                f"（{existing[1].get('渠道')}）领取，凭据 {existing[1].get('凭据号')}，"
                f"原包号 {existing[0].get('包号')}",
                _claim_data(existing[0], existing[1]),
            )

        claim_no = f"LQ-{str(pkg.get('事件编号')).replace('POLL-', '')}-{segment}-{len(pkg.get('领取', [])) + 1:02d}"
        if any(
            c.get("凭据号") == claim_no
            for other in _rows(MODULE) for c in other.get("领取", [])
        ):
            claim_no = f"{claim_no}-{pkg.get('包号')}"
        claim = {
            "凭据号": claim_no,
            "原包号": pkg.get("包号"),
            "事件编号": pkg.get("事件编号"),
            "河段": segment,
            "处置编号": snapshot.get("处置编号", ""),
            "领取人": claimant.strip(),
            "渠道": channel or "线下",
            "状态": "当前",
            "领取时间": now_text(),
            "调查单号": "",
            "调查开始": False,
            "补件接收": False,
            "补件内容": "",
            "补报人": "",
            "处置核销": False,
            "补件核销": False,
            "备注": remark,
        }
        pkg.setdefault("领取", []).append(claim)
        pkg["状态"] = "已领取"
        snapshot["可领取"] = False
        snapshot["当前凭据"] = claim_no
        snapshot["当前领取人"] = claim["领取人"]
        live.update({
            "处置状态": "已领取",
            "领取凭据": claim_no,
            "领取人": claim["领取人"],
            "领取渠道": claim["渠道"],
            "领取时间": claim["领取时间"],
            "凭据性质": "当前凭据",
        })
        refresh_event(event)
        pkg["状态"] = "已领取" if all(
            not seg.get("可领取", True) for seg in pkg.get("河段", [])
        ) else "部分领取"
    return {"package": pkg, "claim": claim, "receipt": decorate_event(event)}


def reopen_claim(
    package_no: str,
    *,
    claim_no: str = "",
    segment: str = "",
) -> dict[str, Any]:
    """页面未返回时重新打开原领取，不重复签发。"""
    pkg = get_package(package_no)
    if pkg is None:
        raise HandoverError(f"交接包 {package_no} 不存在，无法核对原包号")
    claim = None
    if claim_no:
        claim = next((c for c in pkg.get("领取", []) if c.get("凭据号") == claim_no), None)
    if claim is None and segment:
        claim = next((c for c in pkg.get("领取", []) if c.get("河段") == segment), None)
    if claim is None:
        raise HandoverError(f"交接包 {package_no} 下没有可重新打开的原领取")
    event = _find_event(event_no=pkg.get("事件编号"))
    return {
        "package": pkg,
        "claim": claim,
        "receipt": decorate_event(event) if event else {},
        "message": f"已重新打开原领取 {claim.get('凭据号')}，未重复签发凭据",
    }


def receive_supplement(
    package_no: str,
    claim_no: str,
    *,
    disposal_no: str,
    content: str,
    reporter: str = "",
) -> dict[str, Any]:
    """接收原现场补报：必须用原处置编号确认，且一份凭据只能接收一次。"""
    with store.edit_many(MODULE, "pollution_event"):
        pkg, claim, event = _claim_or_raise(package_no, claim_no)
        if claim.get("状态") != "当前":
            raise HandoverError(f"凭据 {claim_no} 状态为{claim.get('状态')}，不能接收补报")
        expected = str(claim.get("处置编号") or "")
        if not disposal_no.strip():
            raise HandoverError("缺少原处置编号，无法确认补件")
        if disposal_no != expected:
            raise HandoverError(f"原处置编号不符：凭据登记为 {expected}，无法确认补件")
        if claim.get("补件接收"):
            raise HandoverError(
                f"{claim.get('河段')}的原现场补报已由{claim.get('补报人') or '先到窗口'}接收，"
                f"同一凭据只能办理一项领用"
            )
        claim["补件接收"] = True
        claim["补件内容"] = content
        claim["补报人"] = reporter or claim.get("领取人", "")
        claim["补件接收时间"] = now_text()
        pkg.setdefault("补件回执", []).append({
            "凭据号": claim_no,
            "河段": claim.get("河段"),
            "处置编号": disposal_no,
            "补报人": claim["补报人"],
            "补件内容": content,
            "接收时间": claim["补件接收时间"],
            "核销状态": "待核销",
        })
        _mark_segment(event, pkg, str(claim.get("河段")), 补件状态="已接收")
        event["补件回执"] = f"{claim.get('河段')}：已接收现场补报（{claim['补报人']}）"
        refresh_event(event)
    return {"package": pkg, "claim": claim, "receipt": decorate_event(event)}


def verify_disposed(
    package_no: str,
    claim_no: str,
    *,
    disposal_no: str,
    note: str = "",
) -> dict[str, Any]:
    """核销已处置范围（与补件分开）。"""
    with store.edit_many(MODULE, "pollution_event"):
        pkg, claim, event = _claim_or_raise(package_no, claim_no)
        if claim.get("状态") != "当前":
            raise HandoverError(f"凭据 {claim_no} 状态为{claim.get('状态')}，不能核销")
        if not disposal_no.strip() or disposal_no != str(claim.get("处置编号")):
            raise HandoverError(f"原处置编号不符：凭据登记为 {claim.get('处置编号')}")
        if claim.get("处置核销"):
            raise HandoverError(f"{claim.get('河段')}的已处置范围已核销，不能重复核销")
        claim["处置核销"] = True
        claim["处置核销时间"] = now_text()
        segment = _mark_segment(event, pkg, str(claim.get("河段")), 处置核销="已核销")
        if _is_done(segment):
            _mark_segment(event, pkg, str(claim.get("河段")), 处置状态="已办")
            claim["状态"] = "已办结"
        refresh_event(event)
    return {"package": pkg, "claim": claim, "receipt": decorate_event(event), "核销说明": note}


def verify_supplement(
    package_no: str,
    claim_no: str,
    *,
    disposal_no: str,
    note: str = "",
) -> dict[str, Any]:
    """核销补件（必须已接收，且与处置范围分开）。"""
    with store.edit_many(MODULE, "pollution_event"):
        pkg, claim, event = _claim_or_raise(package_no, claim_no)
        if claim.get("状态") not in ("当前",):
            raise HandoverError(f"凭据 {claim_no} 状态为{claim.get('状态')}，不能核销")
        if not disposal_no.strip() or disposal_no != str(claim.get("处置编号")):
            raise HandoverError(f"原处置编号不符：凭据登记为 {claim.get('处置编号')}")
        if not claim.get("补件接收"):
            raise HandoverError("尚未接收原现场补报，不能核销补件")
        if claim.get("补件核销"):
            raise HandoverError(f"{claim.get('河段')}的补件已核销，不能重复核销")
        claim["补件核销"] = True
        claim["补件核销时间"] = now_text()
        for receipt in pkg.get("补件回执", []):
            if receipt.get("凭据号") == claim_no:
                receipt["核销状态"] = "已核销"
        segment = _mark_segment(event, pkg, str(claim.get("河段")), 补件核销="已核销")
        if _is_done(segment):
            _mark_segment(event, pkg, str(claim.get("河段")), 处置状态="已办")
            claim["状态"] = "已办结"
        refresh_event(event)
    return {"package": pkg, "claim": claim, "receipt": decorate_event(event), "核销说明": note}


def seek_claim(claim_no: str = "", package_no: str = "") -> tuple[dict[str, Any], dict[str, Any]]:
    """按凭据号或包号查找凭据真实去向。"""
    packages = _rows(MODULE)
    if package_no:
        pkg = next((p for p in packages if p.get("包号") == package_no), None)
        if pkg is None:
            raise HandoverError(f"交接包 {package_no} 不存在")
        claim = next(
            (c for c in pkg.get("领取", []) if not claim_no or c.get("凭据号") == claim_no),
            None,
        )
        if claim is None:
            raise HandoverError(f"交接包 {package_no} 下没有凭据 {claim_no}")
        return pkg, claim
    for pkg in packages:
        for claim in pkg.get("领取", []):
            if claim.get("凭据号") == claim_no:
                return pkg, claim
    raise HandoverError(f"凭据 {claim_no} 不存在，无法从原包号找到去向")


# ---------------------------------------------------------------------------
# 流域调查开始：从处置交接包查验领取范围
# ---------------------------------------------------------------------------

def start_investigation(
    survey_id: int,
    *,
    package_no: str = "",
    claim_no: str = "",
    segment: str = "",
    disposal_no: str = "",
) -> tuple[dict[str, Any], str]:
    with store.edit_many(MODULE, "basin_survey", "pollution_event"):
        survey = store.find("basin_survey", survey_id)
        if survey is None:
            raise HandoverError(f"调查报告 {survey_id} 不存在或已归档")
        if not claim_no:
            raise HandoverError("缺少调查交接凭据号，无法从处置交接包查验领取范围")
        pkg = get_package(package_no) if package_no else None
        if pkg is None:
            pkg, claim = seek_claim(claim_no=claim_no)
            package_no = pkg.get("包号", "")
        else:
            claim = next((c for c in pkg.get("领取", []) if c.get("凭据号") == claim_no), None)
            if claim is None:
                raise HandoverError(f"凭据 {claim_no} 不属于交接包 {package_no}")
        if claim.get("状态") != "当前":
            raise HandoverError(f"凭据 {claim_no} 状态为{claim.get('状态')}，不能开始调查")
        if claim.get("调查开始"):
            raise HandoverError(
                f"{claim.get('河段')}的当前调查交接凭据 {claim_no} 已用于调查单 {claim.get('调查单号')}，"
                f"一项领用只能办理一次",
                _claim_data(pkg, claim),
            )
        if str(survey.get("status")) not in ("待调查", "需补充"):
            raise HandoverError(f"调查报告当前状态为{survey.get('status')}，不能开始调查")
        if segment and segment != claim.get("河段"):
            raise HandoverError(
                f"领取范围不符：凭据 {claim_no} 的领取范围是{claim.get('河段')}，不是{segment}"
            )
        if survey.get("领取凭据") and survey.get("领取凭据") != claim_no:
            raise HandoverError(f"调查报告已关联凭据 {survey.get('领取凭据')}，不能重复领用")
        if disposal_no and disposal_no != str(claim.get("处置编号")):
            raise HandoverError(f"原处置编号不符：凭据登记为 {claim.get('处置编号')}")

        claim["调查开始"] = True
        claim["调查单号"] = str(survey_id)
        claim["调查开始时间"] = now_text()
        survey.update({
            "status": "调查中",
            "pending": True,
            "交接包号": package_no,
            "领取凭据": claim_no,
            "调查河段": claim.get("河段", ""),
            "原处置编号": claim.get("处置编号", ""),
        })
        event = _find_event(event_no=pkg.get("事件编号"))
        if event is not None:
            _mark_segment(event, pkg, str(claim.get("河段")), 处置状态="调查中")
            event["调查回执"] = f"调查单 {survey_id} 已开始（{claim.get('河段')}）"
            refresh_event(event)
            receipt = decorate_event(event)
            receipt_text = receipt.get("交接回执", "")
        else:
            receipt = {}
            receipt_text = ""
    message = f"调查报告已开始调查；领取范围：{claim.get('河段')}（凭据 {claim_no}）；回执 {receipt_text}"
    return {
        "survey": survey,
        "package": pkg,
        "claim": claim,
        "receipt": receipt,
        "message": message,
    }, message


# ---------------------------------------------------------------------------
# 事件回执查询
# ---------------------------------------------------------------------------

def event_receipt(event_id: int | None = None, event_no: str = "") -> dict[str, Any]:
    event = _find_event(event_id, event_no or None)
    if event is None:
        raise HandoverError("污染事件不存在或已归档")
    receipt = decorate_event(event)
    packages = [pkg for pkg in _rows(MODULE) if pkg.get("事件编号") == event.get("事件编号")]
    return {
        "事件": receipt,
        "交接包": packages,
        "回执": {
            "已办河段": receipt.get("已办河段"),
            "待办河段": receipt.get("待办河段"),
            "交接回执": receipt.get("交接回执"),
        },
    }
