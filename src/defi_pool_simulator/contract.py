"""Simio 宽表与 manifest 的 loader、schema 契约与哈希校验。

本模块是 Python 与 Simio 结果文件的共同入口。宽表的 7 个控制列与 67 个
指标列顺序由归档 CSV 冻结；``EXPECTED_METRIC_COLUMNS`` 不读取
``metrics.py``，避免实现侧指标集合的演进悄悄改变结果契约。

manifest 校验的语义：

- ``spec_version`` 不匹配 → 陈旧 manifest；
- 结果 CSV、模型文件或日历集合的 SHA256 不匹配 → 陈旧 manifest；
- 行数、``calendar_mode``、``seed_semantics`` 等结构问题 → manifest 不合法。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

SPEC_VERSION = "1.0.0"

RESULT_CONTROL_COLUMNS: tuple[str, ...] = (
    "scenario",
    "seed",
    "input_id",
    "fee",
    "sigma",
    "mix_level",
    "arbitrage_enabled",
)

# 顺序与 ``simio/results/revised/Simio逐次运行结果.csv`` 的 67 个指标列逐项一致。
EXPECTED_METRIC_COLUMNS: tuple[str, ...] = (
    "Arrivals",
    "Success",
    "SlipReject",
    "StockReject",
    "VolumeA",
    "FeeB",
    "LPAdds",
    "LPRemoves",
    "LPShortfall",
    "LPSkipped",
    "ReserveA",
    "ReserveB",
    "Shares",
    "ExternalPrice",
    "PoolPrice",
    "TheoryIL",
    "LossB",
    "LPNetIncomeB",
    "PoolValueB",
    "SmallCount",
    "SmallAvgSlip",
    "SmallFailures",
    "MediumCount",
    "MediumAvgSlip",
    "MediumFailures",
    "LargeCount",
    "LargeAvgSlip",
    "LargeFailures",
    "RecordedEvents",
    "Snapshots",
    "CompletedEvents",
    "FilledPath",
    "ReserveFailurePath",
    "SlippageFailurePath",
    "QueueMean",
    "RejectPct",
    "OrderDemandA",
    "OrderDemandAtoB",
    "AtoBOrders",
    "SwapNetA",
    "SwapNetB",
    "FeeTokenA",
    "FeeTokenB",
    "LpInA",
    "LpInB",
    "LpOutA",
    "LpOutB",
    "LpInValueB",
    "LpOutValueB",
    "PriceRevaluationB",
    "SwapNonFeeValueB",
    "ArbTrades",
    "ArbNetProfitB",
    "ArbGapNarrowed",
    "ArbFeeMarketB",
    "CustomerFeeMarketB",
    "MarketFeeB",
    "HoldInitialB",
    "IdealPoolB",
    "PassiveShareB",
    "PassiveHoldB",
    "PassiveHoldShortfallB",
    "PassiveVsHoldPct",
    "PassivePnlB",
    "ReserveErrorA",
    "ReserveErrorB",
    "AccountingErrorB",
)

EXPECTED_RESULT_COLUMNS: tuple[str, ...] = (*RESULT_CONTROL_COLUMNS, *EXPECTED_METRIC_COLUMNS)

RESULT_KEY_COLUMNS: tuple[str, ...] = ("scenario", "seed", "input_id")

CALENDAR_TABLES: tuple[str, ...] = (
    "TradeInputs",
    "AddInputs",
    "RemoveInputs",
    "MarketInputs",
)

CALENDAR_MODES: frozenset[str] = frozenset({"common", "independent", "extreme"})

_REPO_ROOT = Path(__file__).resolve().parents[2]


class ContractError(ValueError):
    """结果契约错误的基类。"""


class SchemaError(ContractError):
    """宽表的列、键、数值或行数不符合 schema。"""


class ManifestError(ContractError):
    """manifest 缺失、结构不合法或与结果文件不一致。"""


class StaleManifestError(ManifestError):
    """manifest 指向的规范、模型、日历或结果已经变化。"""


def sha256_file(path: str | Path) -> str:
    """返回文件字节的 SHA256 十六进制摘要。"""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def calendar_set_sha256(calendar_dir: str | Path) -> str:
    """返回一套日历（目录下四个 CSV）的确定性集合摘要。

    算法与实现无关：按文件名排序，逐个写入 ``文件名 + NUL + 文件字节 + NUL``。
    这样既绑定每张表的内容，也绑定文件名，且不依赖目录遍历顺序。
    """
    directory = Path(calendar_dir)
    if not directory.is_dir():
        raise ManifestError(f"日历目录不存在: {directory}")
    files = sorted(path for path in directory.glob("*.csv") if path.is_file())
    if not files:
        raise ManifestError(f"日历目录中没有 CSV: {directory}")
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


@dataclass(frozen=True)
class Manifest:
    """Simio 导出结果的来源清单。"""

    spec_version: str
    model_file: str
    model_sha256: str
    simio_version: str
    calendar_mode: str
    calendar_set_sha256: str
    scenario_grid: tuple[str, ...]
    replication_counts: dict[str, int]
    input_table_row_counts: dict[str, int]
    exported_at: str
    operator: str
    seed_semantics: str
    results_sha256: str
    results_rows: int
    calendar_seed_base: int | None = None
    extra: Mapping[str, Any] = field(default_factory=dict, compare=False)
    manifest_path: Path | None = field(default=None, compare=False, repr=False)


_MANIFEST_FIELDS = frozenset(item.name for item in fields(Manifest))
_REQUIRED_MANIFEST_FIELDS = (
    "spec_version",
    "model_file",
    "model_sha256",
    "simio_version",
    "calendar_mode",
    "calendar_set_sha256",
    "scenario_grid",
    "replication_counts",
    "input_table_row_counts",
    "exported_at",
    "operator",
    "seed_semantics",
    "results_sha256",
    "results_rows",
)


def load_manifest(path: str | Path) -> Manifest:
    """读取并做基本结构校验；哈希与语义校验在 ``validate_manifest``。"""
    manifest_path = Path(path)
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as error:
        raise ManifestError(f"manifest 不存在: {manifest_path}") from error
    except json.JSONDecodeError as error:
        raise ManifestError(f"manifest 不是合法 JSON: {manifest_path}") from error
    if not isinstance(raw, dict):
        raise ManifestError("manifest 顶层必须是 JSON 对象")

    missing = [name for name in _REQUIRED_MANIFEST_FIELDS if name not in raw]
    if missing:
        raise ManifestError(f"manifest 缺少字段: {', '.join(missing)}")

    values = {name: raw[name] for name in _REQUIRED_MANIFEST_FIELDS}
    values["scenario_grid"] = tuple(str(item) for item in raw["scenario_grid"])
    if raw.get("calendar_seed_base") is not None:
        values["calendar_seed_base"] = int(raw["calendar_seed_base"])
    extra = {key: value for key, value in raw.items() if key not in _MANIFEST_FIELDS}
    try:
        return Manifest(
            **values,
            extra=extra,
            manifest_path=manifest_path,
        )
    except (TypeError, ValueError) as error:
        raise ManifestError(f"manifest 字段类型不合法: {error}") from error


def _validate_calendar_mode(manifest: Manifest) -> None:
    if manifest.calendar_mode not in CALENDAR_MODES:
        choices = ", ".join(sorted(CALENDAR_MODES))
        raise ManifestError(
            f"calendar_mode 必须是 {choices}，实际为 {manifest.calendar_mode!r}"
        )


def _validate_seed_semantics(manifest: Manifest) -> None:
    text = str(manifest.seed_semantics).strip().lower()
    mentions_calendar = any(token in text for token in ("calendar", "日历"))
    mentions_label = any(token in text for token in ("label", "标签"))
    if not (mentions_calendar and mentions_label):
        raise ManifestError(
            "seed_semantics 必须说明 seed 是日历标签（calendar label），"
            f"实际为 {manifest.seed_semantics!r}"
        )


def _resolve_model_path(manifest: Manifest, model_path: str | Path | None) -> Path | None:
    if model_path is not None:
        return Path(model_path)
    declared = Path(manifest.model_file)
    candidates: list[Path] = []
    if declared.is_absolute():
        candidates.append(declared)
    else:
        if manifest.manifest_path is not None:
            candidates.append(manifest.manifest_path.parent / declared)
            candidates.append(manifest.manifest_path.parent.parent / declared)
        candidates.extend(
            (
                Path.cwd() / declared,
                _REPO_ROOT / declared,
                _REPO_ROOT / "simio" / declared,
            )
        )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def validate_manifest(
    manifest: Manifest,
    csv_path: str | Path,
    calendar_dir: str | Path | None = None,
    spec_version: str = SPEC_VERSION,
    model_path: str | Path | None = None,
) -> None:
    """校验规范版本、模型/日历/结果哈希、行数与 manifest 语义。"""
    if manifest.spec_version != spec_version:
        raise StaleManifestError(
            f"manifest 规范版本 {manifest.spec_version!r} 与当前 {spec_version!r} 不一致"
        )
    _validate_calendar_mode(manifest)
    _validate_seed_semantics(manifest)

    results_path = Path(csv_path)
    if not results_path.is_file():
        raise ManifestError(f"结果 CSV 不存在: {results_path}")
    actual_results_sha256 = sha256_file(results_path)
    if actual_results_sha256 != manifest.results_sha256:
        raise StaleManifestError(
            f"结果 CSV 哈希不匹配: manifest={manifest.results_sha256}, "
            f"实际={actual_results_sha256}"
        )

    try:
        frame = pd.read_csv(results_path, encoding="utf-8-sig")
    except (OSError, pd.errors.ParserError) as error:
        raise ManifestError(f"结果 CSV 无法读取: {results_path}") from error
    if len(frame) != manifest.results_rows:
        raise ManifestError(
            f"结果行数与 manifest 不符: manifest={manifest.results_rows}, 实际={len(frame)}"
        )

    if calendar_dir is not None:
        actual_calendar_sha256 = calendar_set_sha256(calendar_dir)
        if actual_calendar_sha256 != manifest.calendar_set_sha256:
            raise StaleManifestError(
                f"日历集合哈希不匹配: manifest={manifest.calendar_set_sha256}, "
                f"实际={actual_calendar_sha256}"
            )

    resolved_model = _resolve_model_path(manifest, model_path)
    if resolved_model is None:
        raise ManifestError(f"无法定位模型文件: {manifest.model_file!r}")
    actual_model_sha256 = sha256_file(resolved_model)
    if actual_model_sha256 != manifest.model_sha256:
        raise StaleManifestError(
            f"模型哈希不匹配: manifest={manifest.model_sha256}, "
            f"实际={actual_model_sha256}"
        )


def check_schema(frame: pd.DataFrame, expected_rows: int | None = None) -> None:
    """拒绝缺列、重复键、NaN/Inf 与行数不符的结果宽表。

    只接受 ``scenario, seed, input_id`` 加 67 项指标；不提供 legacy 兼容模式。
    """
    if not isinstance(frame, pd.DataFrame):
        raise SchemaError("结果必须是 pandas DataFrame")
    if frame.columns.duplicated().any():
        duplicated_columns = sorted(set(frame.columns[frame.columns.duplicated()]))
        raise SchemaError(f"结果宽表存在重复列: {', '.join(duplicated_columns)}")

    required = EXPECTED_RESULT_COLUMNS
    missing = [name for name in required if name not in frame.columns]
    if missing:
        raise SchemaError(f"结果宽表缺少列: {', '.join(missing)}")

    subset = frame.loc[:, list(required)]
    null_counts = subset.isna().sum()
    if int(null_counts.sum()) > 0:
        bad = ", ".join(name for name, count in null_counts.items() if count)
        raise SchemaError(f"结果宽表包含 NaN/空值: {bad}")

    numeric = subset.select_dtypes(include=[np.number])
    if not numeric.empty and not np.isfinite(numeric.to_numpy(dtype=float)).all():
        bad = ", ".join(
            name for name in numeric.columns if not np.isfinite(numeric[name].to_numpy(float)).all()
        )
        raise SchemaError(f"结果宽表包含无穷值 (Inf): {bad}")

    keys = RESULT_KEY_COLUMNS
    duplicated = frame.duplicated(subset=list(keys), keep=False)
    if bool(duplicated.any()):
        sample = frame.loc[duplicated, list(keys)].head(5).to_dict(orient="records")
        raise SchemaError(f"结果宽表存在重复键 {keys}: {sample}")

    if expected_rows is not None and len(frame) != int(expected_rows):
        raise SchemaError(f"结果行数不符: 期望 {expected_rows}, 实际 {len(frame)}")


def load_python_results(
    csv_path: str | Path,
    experiment_path: str | Path | None = None,
    *,
    calendar_mode: str | None = None,
    spec_version: str = SPEC_VERSION,
) -> pd.DataFrame:
    """读取 Python 逐次结果，并用同目录 (或显式) ``experiment.json`` 校验来源。

    experiment.json 必须声明 ``spec_version``、``calendar_mode``、``rows`` 与
    ``results_sha256``；任何不一致都视为证据陈旧或不可信。派生表（方案汇总、
    快照）不经过这里，直接读取并注明来源即可。
    """
    path = Path(csv_path)
    if not path.is_file():
        raise SchemaError(f"结果 CSV 不存在: {path}")
    experiment_file = (
        Path(experiment_path)
        if experiment_path is not None
        else path.parent / "experiment.json"
    )
    try:
        raw = json.loads(experiment_file.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as error:
        raise ManifestError(f"Python 证据缺少 experiment.json: {experiment_file}") from error
    except json.JSONDecodeError as error:
        raise ManifestError(
            f"experiment.json 不是合法 JSON: {experiment_file}"
        ) from error
    if not isinstance(raw, dict):
        raise ManifestError("experiment.json 顶层必须是 JSON 对象")
    if raw.get("spec_version") != spec_version:
        raise StaleManifestError(
            f"experiment.json 规范版本 {raw.get('spec_version')!r} 与当前 "
            f"{spec_version!r} 不一致"
        )
    if "calendar_mode" not in raw:
        raise ManifestError("experiment.json 缺少字段: calendar_mode")
    if calendar_mode is not None and raw.get("calendar_mode") != calendar_mode:
        raise ManifestError(
            f"experiment.json calendar_mode={raw.get('calendar_mode')!r}，"
            f"期望 {calendar_mode!r}"
        )

    frame = load_results(path)
    if int(raw.get("rows", -1)) != len(frame):
        raise ManifestError(
            f"实验清单行数与结果不符: experiment={raw.get('rows')!r}, "
            f"实际={len(frame)}"
        )
    if raw.get("results_sha256") != sha256_file(path):
        raise StaleManifestError("Python 结果 CSV 哈希与 experiment.json 不一致")
    return frame


def load_results(csv_path: str | Path, manifest: Manifest | None = None) -> pd.DataFrame:
    """读取 Simio 宽表；给出 manifest 时先做完整契约校验。"""
    path = Path(csv_path)
    if manifest is not None:
        validate_manifest(manifest, path)
    try:
        frame = pd.read_csv(path, encoding="utf-8-sig")
    except FileNotFoundError as error:
        raise SchemaError(f"结果 CSV 不存在: {path}") from error
    except pd.errors.ParserError as error:
        raise SchemaError(f"结果 CSV 无法解析: {path}") from error
    check_schema(frame, expected_rows=manifest.results_rows if manifest else None)
    return frame
