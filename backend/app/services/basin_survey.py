"""流域调查领域服务：开始调查时从处置交接包查验领取范围。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.handover import HandoverError, start_investigation


class BasinSurveyService(BaseModuleService):
    MODULE = "basin_survey"
    ENTITY = "调查报告"
    OPERATION_TERM = "开始调查"
    ACTION_HOLD = None
    LIST_FIELDS = ["调查流域", "调查内容", "地貌特征", "植被覆盖", "水土流失", "调查人", "调查日期", "备注说明"]
    REQUIRED_FIELDS = ["调查流域", "调查内容", "地貌特征"]
    STATUS_ORDER = ["待调查", "调查中", "已报告", "需补充"]
    ACTION_RULES = {"开始调查": "调查中", "提交报告": "已报告", "复核通过": "需补充", "退回补充": "待调查"}
    NEGATIVE_ACTIONS = []

    def run_action(
        self,
        entry_id: int,
        action: str,
        *,
        claim_no: str | None = None,
        package_no: str | None = None,
        segment: str | None = None,
        disposal_no: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        # 开始调查要跨交接包/污染事件/调查单写同一个事务，不能在基类的单模块事务里嵌套。
        if action != "开始调查":
            return super().run_action(entry_id, action)
        try:
            result, message = start_investigation(
                entry_id,
                package_no=package_no or "",
                claim_no=claim_no or "",
                segment=segment or "",
                disposal_no=disposal_no or "",
            )
        except HandoverError as error:
            return None, error.message
        return result["survey"], message
