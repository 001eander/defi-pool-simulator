"""建模规范与 ADR 的结构性契约测试。

只读取仓库内的规范文本与冻结的结果列契约，不依赖 Simio、pandas、归档结果
或正在运行的桌面会话。这里不做脆弱的长文本子串断言，只锁定结构：
67 项指标逐项同序、关键章节存在、ADR 文件存在。
"""

import re
from pathlib import Path

from defi_pool_simulator.contract import EXPECTED_METRIC_COLUMNS

ROOT = Path(__file__).resolve().parents[1]
SPEC_PATH = ROOT / "docs" / "modeling-spec.md"
ADR_PATH = ROOT / "docs" / "adr" / "0002-modeling-spec-single-source.md"

EXPECTED_METRIC_COUNT = 67
REQUIRED_TERMS = ("事件顺序", "统计等价", "极端值", "会计恒等式", "允许差异")


def _read_spec() -> str:
    assert SPEC_PATH.is_file(), f"缺少建模规范：{SPEC_PATH}"
    return SPEC_PATH.read_text(encoding="utf-8")


def _metric_section(text: str) -> str:
    start = text.index("### 6.2")
    end = text.index("### 6.3")
    return text[start:end]


def _spec_metrics(text: str) -> list[str]:
    """从 §6.2 指标表中提取首列被反引号包裹的指标名。"""
    section = _metric_section(text)
    return re.findall(r"^\|\s*`([A-Za-z][A-Za-z0-9]*)`\s*\|", section, flags=re.MULTILINE)


def test_spec_covers_required_sections_and_terms() -> None:
    text = _read_spec()
    missing = [term for term in REQUIRED_TERMS if term not in text]
    assert not missing, f"建模规范缺少必要章节/术语：{missing}"


def test_spec_metric_table_matches_frozen_contract_in_order() -> None:
    spec_metrics = _spec_metrics(_read_spec())

    assert len(spec_metrics) == EXPECTED_METRIC_COUNT, (
        f"规范指标表应有 {EXPECTED_METRIC_COUNT} 项，实际 {len(spec_metrics)} 项"
    )
    assert len(set(spec_metrics)) == len(spec_metrics), "规范指标表存在重复指标名"
    assert tuple(spec_metrics) == EXPECTED_METRIC_COLUMNS, (
        "规范指标表与冻结的 67 项结果契约在名称或顺序上不一致"
    )


def test_x6_uses_the_reachable_conservative_bound() -> None:
    """§7 X6 必须使用可达的 0.9999 下界，并保留解析值作为核对依据。"""
    text = _read_spec()
    section = text[text.index("## 7.") : text.index("## 8.")]
    row = next(line for line in section.splitlines() if line.startswith("| X6 |"))

    assert "0.9999 <= TheoryIL < 1" in row
    assert "0.999998 <= TheoryIL" not in row
    assert "0.99999717" in row
    assert "0.9999553" in row


def test_adr_file_records_the_single_source_decision() -> None:
    assert ADR_PATH.is_file(), f"缺少 ADR-0002：{ADR_PATH}"
    text = ADR_PATH.read_text(encoding="utf-8")
    assert text.strip(), "ADR-0002 不能为空"
