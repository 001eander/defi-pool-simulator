"""生成 Simio 运行包：共同/独立日历四张表、manifest 模板与 runbook。

运行包是冻结的输入工件。共同日历（20261026–20261055，RunID 1–10、12–31）
由 Python 与 Simio 共同读取；Simio 独立日历（20281026–20281055，RunID 1–30）
用于非配对 Welch 复核。脚本只生成文件，不启动或修改 Simio。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC = _REPO_ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from defi_pool_simulator.calendar import build_calendar  # noqa: E402
from defi_pool_simulator.contract import (  # noqa: E402
    CALENDAR_TABLES,
    SPEC_VERSION,
    sha256_file,
)
from defi_pool_simulator.contract import (  # noqa: E402
    calendar_set_sha256 as compute_calendar_set_sha256,
)
from defi_pool_simulator.parameters import (  # noqa: E402
    DEFAULT_PARAMETERS,
    SEEDS_PER_SET,
    CalendarSet,
    SimulationParameters,
    seeds_for,
)

SIMIO_VERSION = "21.298.57236.0"
DEFAULT_MODEL_FILE = _REPO_ROOT / "simio" / "model" / "DeFiPool_Revised_20261127.spfx"
SCENARIO_GRID: tuple[str, ...] = (
    "S1",
    "S2",
    "S3",
    "S4",
    "S5",
    "S6",
    "S7",
    "S8",
    "ArbOffS1",
    "ArbOffS3",
)
REPLICATION_COUNTS: dict[str, int] = {name: SEEDS_PER_SET for name in SCENARIO_GRID}

_TABLE_ATTRS = {
    "TradeInputs": "trade_table",
    "AddInputs": "add_table",
    "RemoveInputs": "remove_table",
    "MarketInputs": "market_table",
}


@dataclass(frozen=True)
class CalendarSetInfo:
    """一套已写入磁盘的日历。"""

    mode: str
    directory: Path
    seeds: tuple[int, ...]
    run_ids: tuple[int, ...]
    row_counts: dict[str, int]
    calendar_set_sha256: str


@dataclass(frozen=True)
class RunPack:
    """运行包生成结果，供测试与 T6/T7 使用。"""

    output_dir: Path
    common: CalendarSetInfo
    independent: CalendarSetInfo
    model_file: str
    model_sha256: str
    manifest_template_path: Path
    runbook_path: Path


def _display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(_REPO_ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def _write_table(frame: pd.DataFrame, path: Path) -> None:
    frame.to_csv(
        path,
        index=False,
        encoding="utf-8-sig",
        lineterminator="\n",
    )


def _write_sha256sums(directory: Path) -> None:
    lines = []
    for table in CALENDAR_TABLES:
        path = directory / f"{table}.csv"
        lines.append(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}")
    (directory / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _build_calendar_set(
    output_dir: Path,
    mode: str,
    calendar_set: CalendarSet,
    seeds: tuple[int, ...],
    params: SimulationParameters,
) -> CalendarSetInfo:
    calendars = [build_calendar(seed, calendar_set, params) for seed in seeds]
    directory = output_dir / mode
    directory.mkdir(parents=True, exist_ok=True)

    row_counts: dict[str, int] = {}
    for table, attr in _TABLE_ATTRS.items():
        frames = [getattr(calendar, attr) for calendar in calendars]
        merged = pd.concat(frames, ignore_index=True)
        _write_table(merged, directory / f"{table}.csv")
        row_counts[table] = int(len(merged))

    _write_sha256sums(directory)
    return CalendarSetInfo(
        mode=mode,
        directory=directory,
        seeds=tuple(seeds),
        run_ids=tuple(calendar.run_id for calendar in calendars),
        row_counts=row_counts,
        calendar_set_sha256=compute_calendar_set_sha256(directory),
    )


def _manifest_template(
    common: CalendarSetInfo,
    independent: CalendarSetInfo,
    model_file: Path,
    model_sha256: str,
) -> dict[str, object]:
    return {
        "spec_version": SPEC_VERSION,
        "model_file": _display_path(model_file),
        "model_sha256": model_sha256,
        "simio_version": SIMIO_VERSION,
        "calendar_mode": "<common|independent>",
        "calendar_seed_base": "<20261026|20281026>",
        "calendar_set_sha256": "<见 calendar_sets[mode].calendar_set_sha256>",
        "scenario_grid": list(SCENARIO_GRID),
        "replication_counts": dict(REPLICATION_COUNTS),
        "input_table_row_counts": "<见 calendar_sets[mode].row_counts>",
        "exported_at": "<ISO-8601 UTC 时间>",
        "operator": "<导出者>",
        "seed_semantics": "seed 是日历标签（calendar label），不是 Simio 随机数种子",
        "results_sha256": "<导出后填写>",
        "results_rows": "<导出后填写>",
        "calendar_sets": {
            "common": {
                "directory": "common",
                "seeds": list(common.seeds),
                "run_ids": list(common.run_ids),
                "row_counts": common.row_counts,
                "calendar_set_sha256": common.calendar_set_sha256,
            },
            "independent": {
                "directory": "independent",
                "seeds": list(independent.seeds),
                "run_ids": list(independent.run_ids),
                "row_counts": independent.row_counts,
                "calendar_set_sha256": independent.calendar_set_sha256,
            },
        },
    }


def _runbook(common: CalendarSetInfo, independent: CalendarSetInfo, model_file: Path) -> str:
    common_rows = ", ".join(f"{name} {count:,}" for name, count in common.row_counts.items())
    independent_rows = ", ".join(
        f"{name} {count:,}" for name, count in independent.row_counts.items()
    )
    return f"""# Simio 运行手册（T5 运行包）

- 建模规范版本：`{SPEC_VERSION}`
- Simio 版本：`{SIMIO_VERSION}`
- 修订版模型：`{_display_path(model_file)}`
- 模型 SHA256：`{sha256_file(model_file) if model_file.is_file() else "<模型文件缺失>"}`

## 1. 日历集

| 集合 | 目录 | 种子标签 | RunID | 行数 | 集合 SHA256 |
| --- | --- | --- | --- | --- | --- |
| 共同 | `common/` | 20261026–20261055 | 1–10、12–31 | {common_rows} | `{common.calendar_set_sha256}` |
| 独立 | `independent/` | 20281026–20281055 | 1–30 | {independent_rows} | `{independent.calendar_set_sha256}` |

`seed` 是日历标签（calendar label），不是 Simio 随机数种子。共同集由 Python 与
Simio 读取同一批 CSV；独立集只用于非配对 Welch 复核，不能与共同集混用。

## 2. 实验

- 正式方案：`Revised_S1` … `Revised_S8`（8 个）。
- 套利对照：`Revised_ArbOffS1`、`Revised_ArbOffS3`。
- 每个实验 30 个场景；场景名沿用 `Seed20261026` … `Seed20261055`。
- 每个场景 `ReplicationsRequired = 1`、`Active = true`。

## 3. ArbOff 扩场景步骤

`Revised_ArbOffS1`、`Revised_ArbOffS3` 归档时只有 3 个场景。重跑前先扩到 30 个：

1. 用 `add_scenario` 为两个实验添加 `Seed20261029` … `Seed20261055`（共 27 个）。
2. 对每个新场景用 `set_scenario_control_value` 设置：
   - `CalendarRun`：按共同日历映射 1–10、12–31（`Seed20261055` 对应 31，跳过 11）；
   - `FeeRate = 0.003`；
   - `HighVolatility = 0`；
   - `HighLargeMix = 0`；
   - `EnableArbitrage = 0`；
   - `ArbFixedCostB = 25`；
   - `CustomerTolerance = 0.03`。
3. 设置 `ReplicationsRequired = 1`、`Active = true`。
4. 用 `get_experiment_scenarios` 复核 30 个场景及其控制值。

## 4. 共同日历运行与导出

1. 确认模型内嵌表或导入 `common/` 下四张 CSV；`TradeInputs` 8 列，
   `MarketInputs` 含 `HighVolPrice`。
2. 依次运行 10 个实验；正式 240 次归档已存在，重跑结果应与之一致。
3. 导出：

```bash
python simio/run_pack/export_simio_results.py \\
  --experiments Revised_S1,Revised_S2,Revised_S3,Revised_S4,Revised_S5,Revised_S6,Revised_S7,Revised_S8,Revised_ArbOffS1,Revised_ArbOffS3 \\
  --mode common \\
  --calendar-dir simio/run_pack/common \\
  --output simio/results/revised/common/Simio逐次运行结果.csv \\
  --manifest simio/results/revised/common/manifest.json
```

## 5. 独立日历运行与导出

1. 从 `independent/` 读取四张表，用 `set_table_data` 分批写入（`clearExisting=true`、
   `startRow=0`；`TradeInputs` 每批 3000–5000 行）。
2. 独立集 RunID 为 1–30；实验场景的 `CalendarRun` 同样改为 1–30。
3. 场景名仍是 `Seed20261026` … `Seed20261055`，但输出 `seed` 必须重写为
   20281026–20281055。导出时加 `--seed-base 20281026 --seed-from-calendar-run`：

```bash
python simio/run_pack/export_simio_results.py \\
  --experiments Revised_S1,Revised_S2,Revised_S3,Revised_S4,Revised_S5,Revised_S6,Revised_S7,Revised_S8,Revised_ArbOffS1,Revised_ArbOffS3 \\
  --mode independent \\
  --seed-base 20281026 \\
  --seed-from-calendar-run \\
  --calendar-dir simio/run_pack/independent \\
  --output simio/results/revised/independent/Simio逐次运行结果.csv \\
  --manifest simio/results/revised/independent/manifest.json
```

## 6. 失败停止规则

- 不启动、不修改、不保存业务逻辑；只做只读导出与输入表导入。
- `set_table_data` 失败、实验未完成、响应不可用、场景数不是 30、或导出行数不是 300：
  **立即停止**，保留运行包与错误报告，不覆盖已有归档，不伪造任何结果。
- 重跑共同日历时若与 246 行归档的 240 个正式行不一致：停止并报告，不覆盖归档。
- 导出后用 `contract.validate_manifest` 校验行数、唯一键、67 列顺序与三个 SHA256。
"""


def generate_run_pack(
    output_dir: str | Path | None = None,
    model_path: str | Path | None = None,
    params: SimulationParameters = DEFAULT_PARAMETERS,
) -> RunPack:
    """生成两套日历、manifest 模板与 runbook，返回产物元数据。"""
    output = Path(output_dir) if output_dir is not None else Path(__file__).resolve().parent
    output.mkdir(parents=True, exist_ok=True)

    model_file = Path(model_path) if model_path is not None else DEFAULT_MODEL_FILE
    model_sha256 = sha256_file(model_file) if model_file.is_file() else ""

    common = _build_calendar_set(
        output,
        "common",
        CalendarSet.COMMON,
        seeds_for(CalendarSet.COMMON),
        params,
    )
    independent = _build_calendar_set(
        output,
        "independent",
        CalendarSet.SIMIO_INDEPENDENT,
        seeds_for(CalendarSet.SIMIO_INDEPENDENT),
        params,
    )

    template_path = output / "manifest_template.json"
    template_path.write_text(
        json.dumps(
            _manifest_template(common, independent, model_file, model_sha256),
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    runbook_path = output / "RUNBOOK.md"
    runbook_path.write_text(_runbook(common, independent, model_file), encoding="utf-8")

    return RunPack(
        output_dir=output,
        common=common,
        independent=independent,
        model_file=_display_path(model_file),
        model_sha256=model_sha256,
        manifest_template_path=template_path,
        runbook_path=runbook_path,
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="生成 T5 Simio 运行包")
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="运行包输出目录（默认：本脚本所在目录）",
    )
    parser.add_argument(
        "--model",
        type=Path,
        default=DEFAULT_MODEL_FILE,
        help="修订版 .spfx 模型路径（用于 manifest 哈希）",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    pack = generate_run_pack(args.output, args.model)
    print(f"运行包已生成: {pack.output_dir}")
    print(f"共同日历 SHA256: {pack.common.calendar_set_sha256}")
    print(f"独立日历 SHA256: {pack.independent.calendar_set_sha256}")
    print(f"manifest 模板: {pack.manifest_template_path}")
    print(f"runbook: {pack.runbook_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
