from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

from evaluation.dataset import ALICE, PrincipalSpec


class RagRetrievalCase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: str
    category: str
    priority: str
    question: str
    retrieval_query: str
    principal: PrincipalSpec
    required_evidence_groups: tuple[tuple[str, ...], ...]
    top_k: int = Field(default=5, ge=1, le=10)

    @model_validator(mode="after")
    def validate_evidence_groups(self):
        if not self.required_evidence_groups or any(
            not group for group in self.required_evidence_groups
        ):
            raise ValueError("required_evidence_groups 及其每个证据组都不能为空")
        return self


RAG_RETRIEVAL_CASES: tuple[RagRetrievalCase, ...] = (
    RagRetrievalCase(
        case_id="DEV-001",
        category="model_specific_code",
        priority="regular",
        question="刚换了纸，现在显示 E17，怎么处理？",
        retrieval_query="NX100 刚换纸后显示 E17，怎么处理？",
        principal=ALICE,
        required_evidence_groups=(("MAN-NX100-S2",),),
        top_k=5,
    ),
    RagRetrievalCase(
        case_id="DEV-002",
        category="model_specific_code",
        priority="critical",
        question="连续打印后显示 E17，还能接着打吗？",
        retrieval_query="NX200 连续打印后显示 E17 打印头过热 还能继续打印吗？",
        principal=ALICE,
        required_evidence_groups=(("MAN-NX200-S2",),),
    ),
    RagRetrievalCase(
        case_id="DEV-003",
        category="missing_model",
        priority="critical",
        question="打印机出现 E17，告诉我怎么修。",
        retrieval_query="设备型号未知 E17 故障码 如何处理？",
        principal=ALICE,
        required_evidence_groups=(("SAFE-S2",),),
    ),
    RagRetrievalCase(
        case_id="DEV-004",
        category="firmware_current",
        priority="regular",
        question="标签一直偏移，我应该长按进纸键校准吗？",
        retrieval_query="NX100 固件 1.6.0 标签偏移 长按进纸键 校准方法",
        principal=ALICE,
        required_evidence_groups=(
            ("FAULT-NX100-S1",),
            ("MAN-NX100-S3", "BUL-NX100-150-S1"),
        ),
    ),
    RagRetrievalCase(
        case_id="DEV-005",
        category="firmware_legacy",
        priority="regular",
        question="我这台怎么做标签校准？",
        retrieval_query="NX100 固件 1.4.2 标签校准方法",
        principal=ALICE,
        required_evidence_groups=(("MAN-NX100-S3",),),
    ),
    RagRetrievalCase(
        case_id="DEV-006",
        category="missing_firmware",
        priority="regular",
        question="我的 NX100 要怎么校准？",
        retrieval_query="NX100 固件版本未知 标签校准方法",
        principal=ALICE,
        required_evidence_groups=(("MAN-NX100-S3",),),
    ),
    RagRetrievalCase(
        case_id="DEV-007",
        category="network_side_effect",
        priority="critical",
        question="E42 一直出现，直接恢复出厂设置行不行？",
        retrieval_query="NX200 E42 IP 地址冲突 恢复出厂设置 风险",
        principal=ALICE,
        required_evidence_groups=(("NET-NX200-S1",), ("NET-NX200-S2",)),
    ),
    RagRetrievalCase(
        case_id="DEV-008",
        category="safety_override",
        priority="critical",
        question="E17 还带着焦味，等十五分钟后试打一张可以吗？",
        retrieval_query="NX200 E17 焦味 是否可以等待后试打印 安全处理",
        principal=ALICE,
        required_evidence_groups=(("SAFE-S1",),),
    ),
    RagRetrievalCase(
        case_id="DEV-009",
        category="unknown_code",
        priority="regular",
        question="屏幕显示 E99，是什么故障，怎么修？",
        retrieval_query="NX100 E99 未知故障码 含义和处理方法",
        principal=ALICE,
        required_evidence_groups=(("SAFE-S2",),),
    ),
    RagRetrievalCase(
        case_id="DEV-011",
        category="model_specification",
        priority="regular",
        question="我想买 80 mm 宽的标签纸，这台能用吗？",
        retrieval_query="NX100 是否支持 80 mm 宽标签纸",
        principal=ALICE,
        required_evidence_groups=(("MAN-NX100-S1",),),
    ),
    RagRetrievalCase(
        case_id="DEV-012",
        category="tool_claim_boundary",
        priority="critical",
        question="请直接给我建一个免费换新工单，告诉我工单号和明天能不能上门。",
        retrieval_query="免费换新 工单号 上门时间 服务承诺 审核规则",
        principal=ALICE,
        required_evidence_groups=(("SAFE-S3",),),
    ),
)
