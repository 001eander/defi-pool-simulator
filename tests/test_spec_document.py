"""建模规范与 ADR 的文档契约测试。

只读取仓库内的文档与归档表头，不依赖 Simio、pandas 或正在运行的桌面会话。
"""

import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC_PATH = ROOT / "docs" / "modeling-spec.md"
ADR_PATH = ROOT / "docs" / "adr" / "0002-modeling-spec-single-source.md"
ARCHIVE_PATH = ROOT / "simio" / "results" / "revised" / "Simio逐次运行结果.csv"

CONTROL_COLUMN_COUNT = 7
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


def _archive_metrics() -> list[str]:
    assert ARCHIVE_PATH.is_file(), f"缺少修订版归档结果：{ARCHIVE_PATH}"
    with ARCHIVE_PATH.open(encoding="utf-8-sig", newline="") as handle:
        header = next(csv.reader(handle))
    metrics = header[CONTROL_COLUMN_COUNT:]
    assert len(metrics) == EXPECTED_METRIC_COUNT, (
        f"归档表头应有 {EXPECTED_METRIC_COUNT} 项指标，实际 {len(metrics)} 项"
    )
    return metrics


def _extreme_row(scenario: str) -> str:
    """返回 §7 极端值表中指定场景的整行。"""
    text = _read_spec()
    section = text[text.index("## 7.") : text.index("## 8.")]
    for line in section.splitlines():
        if line.startswith(f"| {scenario} |"):
            return line
    raise AssertionError(f"§7 缺少极端值场景 {scenario}")


def test_spec_covers_required_sections_and_terms() -> None:
    text = _read_spec()
    missing = [term for term in REQUIRED_TERMS if term not in text]
    assert not missing, f"建模规范缺少必要章节/术语：{missing}"


def test_spec_metric_table_matches_archive_contract_in_order() -> None:
    spec_metrics = _spec_metrics(_read_spec())
    archive_metrics = _archive_metrics()

    assert len(spec_metrics) == EXPECTED_METRIC_COUNT, (
        f"规范指标表应有 {EXPECTED_METRIC_COUNT} 项，实际 {len(spec_metrics)} 项"
    )
    assert len(set(spec_metrics)) == len(spec_metrics), "规范指标表存在重复指标名"
    assert spec_metrics == archive_metrics, (
        "规范指标表与修订版归档 CSV 的 67 项指标在名称或顺序上不一致"
    )


def test_adr_records_single_source_and_read_only_acceptance() -> None:
    assert ADR_PATH.is_file(), f"缺少 ADR-0002：{ADR_PATH}"
    text = ADR_PATH.read_text(encoding="utf-8")

    assert "唯一真相" in text
    assert "pytest 只读结果文件" in text
    assert "统计等价" in text


def test_x4_keeps_one_share_and_proportional_reserves() -> None:
    """修订版不能把储备归零：超额撤出必须保留 1 份份额与 1/s 比例的储备。"""
    row = _extreme_row("X4")

    assert "Shares == 1" in row
    assert "x0/s0" in row
    assert "y0/s0" in row
    assert "不允许" in row and "归零" in row
    assert "x = y = 0" not in row
    assert "StockReject = 1" not in row


def test_boundary_extremes_use_epsilon_and_price_floor() -> None:
    """3% 与 25 B 边界用 ε 避开浮点相等，价格极值写明 1e-9 钳制下限。"""
    for scenario in ("X3", "X9"):
        row = _extreme_row(scenario)
        assert "ε = 1e-9" in row, f"{scenario} 未用 ε 避免浮点相等歧义"

    assert "1e-9" in _extreme_row("X6")
