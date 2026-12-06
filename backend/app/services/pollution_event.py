"""污染事件领域服务：事件档案按河段拆分移交，列表直接展示哪处已办、哪处待办。"""
from __future__ import annotations

from typing import Any

from app.services import handover
from app.services.base import BaseModuleService
from app.store import store


class PollutionEventService(BaseModuleService):
    MODULE = "pollution_event"
    ENTITY = "事件档案"
    OPERATION_TERM = "接报登记"
    ACTION_HOLD = None
    LIST_FIELDS = ["事件编号", "发生河段", "污染物", "污染范围", "处置措施", "记录人", "发生日期", "备注说明"]
    REQUIRED_FIELDS = ["事件编号", "发生河段", "污染物"]
    # 导出清单时带上按河段拆开的办理回执，便于线下核对。
    EXPORT_FIELDS = LIST_FIELDS + ["河段分项", "交接包号"]
    STATUS_ORDER = ["新发生", "处置中", "已控制", "已消除", "已结案"]
    ACTION_RULES = {"接报登记": "处置中", "开展处置": "已控制", "解除警报": "已消除", "结案归档": "已结案"}
    NEGATIVE_ACTIONS = []

    def list_entries(self, **kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        rows, total = super().list_entries(**kwargs)
        return [handover.decorate_event(row) for row in rows], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        row = super().get_entry(entry_id)
        return handover.decorate_event(row) if row is not None else None

    def _run_action(
        self,
        entry_id: int,
        action: str,
        *,
        claim_no: str | None = None,
        package_no: str | None = None,
        segment: str | None = None,
        disposal_no: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        # 事件已按河段移交后，整段动作只能落到未办河段，不能替历史凭据改状态。
        entry = store.find(self.MODULE, entry_id)
        if entry is not None and isinstance(entry.get("河段明细"), list) and entry["河段明细"]:
            open_segments = [
                seg for seg in entry["河段明细"]
                if not handover.segment_done(seg)
            ]
            if not open_segments:
                return None, f"{self.ENTITY}的河段均已办结，只能由历史凭据核对，不能整段{action}"
        result = super()._run_action(entry_id, action)
        if result[0] is not None:
            handover.refresh_event(result[0])
        return result
