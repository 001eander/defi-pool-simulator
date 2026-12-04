"""通过 Simio 桌面 JSON-RPC（只读）导出逐次结果宽表与 manifest。

脚本不启动、修改或保存 Simio 模型；它只调用 ``get_experiment_scenarios``、
``get_scenario_control_values``、``get_scenario_response_value_for_replication``
等只读工具，把每个实验 × 场景 × replication 的 67 项响应拼成宽表。

独立日历运行时，场景名仍沿用 ``Seed20261026`` …，但输入日历来自 Simio
独立集 20281026–20281055。使用 ``--seed-base 20281026 --seed-from-calendar-run``
把输出 ``seed`` 重写为 ``seed_base + (CalendarRun - 1)``，避免 T9 复核误用
共同日历标签。
"""

from __future__ import annotations

import argparse
import getpass
import json
import re
import sys
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC = _REPO_ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from defi_pool_simulator.contract import (  # noqa: E402
    CALENDAR_TABLES,
    EXPECTED_METRIC_COLUMNS,
    EXPECTED_RESULT_COLUMNS,
    SPEC_VERSION,
    calendar_set_sha256,
    sha256_file,
)
from defi_pool_simulator.parameters import (  # noqa: E402
    CALENDAR_SEED_BASES,
    DEFAULT_PARAMETERS,
    SCENARIOS_BY_NAME,
    CalendarSet,
)

DEFAULT_BASE_URL = "http://localhost:51310"
DEFAULT_SIMIO_MODEL_PATH = "/Project/DeFiPool"
DEFAULT_MODEL_FILE = _REPO_ROOT / "simio" / "model" / "DeFiPool_Revised_20261127.spfx"
RUN_PACK_DIR = Path(__file__).resolve().parent
SIMIO_VERSION = "21.298.57236.0"

DEFAULT_EXPERIMENTS: tuple[str, ...] = (
    "Revised_S1",
    "Revised_S2",
    "Revised_S3",
    "Revised_S4",
    "Revised_S5",
    "Revised_S6",
    "Revised_S7",
    "Revised_S8",
    "Revised_ArbOffS1",
    "Revised_ArbOffS3",
)

KNOWN_CONTROLS: tuple[str, ...] = (
    "CalendarRun",
    "FeeRate",
    "HighVolatility",
    "HighLargeMix",
    "EnableArbitrage",
    "ArbFixedCostB",
    "CustomerTolerance",
)

SEED_SEMANTICS = "seed 是日历标签（calendar label），不是 Simio 随机数种子"


class JsonRpcError(RuntimeError):
    """Simio JSON-RPC 调用失败。"""


# ---------------------------------------------------------------------------
# 纯函数：拼装行与 seed 标签
# ---------------------------------------------------------------------------


def scenario_label(experiment_name: str) -> str:
    """把 Simio 实验名 ``Revised_S1`` 映射为结果 scenario ``S1``。"""
    return experiment_name[len("Revised_") :] if experiment_name.startswith("Revised_") else experiment_name


def parse_seed_from_name(scenario_name: str) -> int:
    """从场景名 ``Seed20261026`` 解析 seed 标签。"""
    match = re.search(r"(\d+)\s*$", scenario_name)
    if match is None:
        raise ValueError(f"无法从场景名解析 seed: {scenario_name!r}")
    return int(match.group(1))


def resolve_seed(
    scenario_name: str,
    calendar_run: int,
    seed_base: int | None = None,
    seed_from_calendar_run: bool = False,
    seed_offset: int = -1,
) -> int:
    """共同日历从场景名解析 seed；独立/极端日历按 RunID 重写 seed 标签。

    ``seed_offset`` 默认 ``-1`` 保持独立日历的 ``base + RunID - 1`` 语义；
    极端值场景传入 ``0``，使用 ``base + RunID``（标定 90000000 + CalendarRun）。
    """
    if seed_from_calendar_run:
        if seed_base is None:
            raise ValueError("--seed-from-calendar-run 需要同时提供 --seed-base")
        run = int(calendar_run)
        if run < 1:
            raise ValueError(f"CalendarRun 必须从 1 开始，实际为 {calendar_run!r}")
        return int(seed_base) + run + int(seed_offset)
    return parse_seed_from_name(scenario_name)


def _as_int(value: Any, default: int = 0) -> int:
    if value is None:
        return default
    if isinstance(value, bool):
        return int(value)
    return int(float(value))


def _control(controls: Mapping[str, Any], name: str, default: Any) -> Any:
    for key, value in controls.items():
        if str(key).lower() == name.lower():
            return value
    return default


def resolve_control_columns(
    scenario: str, controls: Mapping[str, Any]
) -> tuple[float, float, int, int]:
    """把实验控制值映射为 ``fee, sigma, mix_level, arbitrage_enabled``。"""
    label = scenario_label(scenario)
    spec = SCENARIOS_BY_NAME.get(label)

    fee_raw = _control(controls, "FeeRate", spec.fee if spec else None)
    fee = 0.0 if fee_raw is None else float(fee_raw)

    sigma_raw = _control(controls, "HighVolatility", None)
    if sigma_raw is None:
        sigma = spec.sigma if spec else DEFAULT_PARAMETERS.base_price_sigma
    else:
        high_vol = float(sigma_raw)
        if high_vol in (0.0, 1.0):
            sigma = (
                DEFAULT_PARAMETERS.high_price_sigma
                if int(high_vol)
                else DEFAULT_PARAMETERS.base_price_sigma
            )
        else:
            sigma = high_vol

    mix_raw = _control(controls, "HighLargeMix", spec.mix_level if spec else 0)
    arb_raw = _control(
        controls,
        "EnableArbitrage",
        int(spec.arbitrage_enabled) if spec else 1,
    )
    return fee, float(sigma), _as_int(mix_raw), _as_int(arb_raw, default=1)


def build_result_row(
    scenario: str,
    seed: int,
    calendar_run: int,
    controls: Mapping[str, Any],
    values: Mapping[str, float],
    scenario_label_override: str | None = None,
) -> dict[str, Any]:
    """拼装一行宽表；响应缺失时立即失败，绝不填零伪造。

    ``scenario`` 始终是 Simio 实验名（用于控制值兜底），而结果 ``scenario``
    默认取去掉 ``Revised_`` 前缀的实验名；极端值场景传入
    ``scenario_label_override`` 以改用场景名。
    """
    missing = [name for name in EXPECTED_METRIC_COLUMNS if name not in values]
    if missing:
        raise ValueError(f"缺少响应: {', '.join(missing)}")

    fee, sigma, mix_level, arbitrage_enabled = resolve_control_columns(scenario, controls)
    row: dict[str, Any] = {
        "scenario": scenario_label_override or scenario_label(scenario),
        "seed": int(seed),
        "input_id": int(calendar_run),
        "fee": fee,
        "sigma": sigma,
        "mix_level": mix_level,
        "arbitrage_enabled": arbitrage_enabled,
    }
    row.update({name: float(values[name]) for name in EXPECTED_METRIC_COLUMNS})
    return row


# ---------------------------------------------------------------------------
# JSON-RPC 客户端（标准库 urllib）
# ---------------------------------------------------------------------------


def _parse_jsonrpc_body(body: str) -> dict[str, Any]:
    text = body.strip()
    if not text:
        return {}
    if text.startswith("{"):
        return json.loads(text)
    for line in body.splitlines():
        if line.startswith("data:"):
            data = line[5:].strip()
            if data:
                return json.loads(data)
    raise JsonRpcError(f"无法解析 JSON-RPC 响应: {text[:200]!r}")


class JsonRpcClient:
    """最小 MCP JSON-RPC 客户端；``opener`` 可注入以便离线测试。"""

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 120.0,
        opener: Any | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/") + "/"
        self.timeout = timeout
        self._opener = opener or urllib.request.urlopen
        self._next_id = 1

    def _post(self, payload: dict[str, Any], expect_response: bool = True) -> dict[str, Any] | None:
        request = urllib.request.Request(
            self.base_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            },
        )
        try:
            with self._opener(request, timeout=self.timeout) as response:
                body = response.read().decode("utf-8")
        except (urllib.error.URLError, OSError) as error:
            raise JsonRpcError(f"无法连接 Simio JSON-RPC {self.base_url}: {error}") from error
        if not expect_response:
            return None
        return _parse_jsonrpc_body(body)

    def call(
        self,
        method: str,
        params: Mapping[str, Any] | None = None,
        notify: bool = False,
    ) -> Any:
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = dict(params)
        if not notify:
            payload["id"] = self._next_id
            self._next_id += 1
        response = self._post(payload, expect_response=not notify)
        if response is None:
            return None
        if "error" in response:
            raise JsonRpcError(f"{method} 失败: {response['error']}")
        return response.get("result")

    def initialize(self) -> None:
        self.call(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "defi-pool-simulator-run-pack", "version": SPEC_VERSION},
            },
        )
        self.call("notifications/initialized", {}, notify=True)

    def call_tool(self, name: str, arguments: Mapping[str, Any] | None = None) -> Any:
        result = self.call(
            "tools/call",
            {"name": name, "arguments": dict(arguments or {})},
        )
        if isinstance(result, dict) and "content" in result:
            content = result.get("content") or []
            if not content:
                raise JsonRpcError(f"{name} 返回空 content")
            text = content[0].get("text") if isinstance(content[0], dict) else None
            if text is None:
                return result
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return text
        return result


# ---------------------------------------------------------------------------
# 场景枚举与响应读取
# ---------------------------------------------------------------------------


def _extract_primary_response_allowed_values(node: Any) -> tuple[str, ...] | None:
    if isinstance(node, dict):
        label = str(
            node.get("name")
            or node.get("displayName")
            or node.get("propertyName")
            or node.get("key")
            or ""
        )
        if label.strip().lower() == "primary response":
            for key in ("allowedValues", "allowed_values", "values", "options"):
                values = node.get(key)
                if isinstance(values, list) and all(isinstance(item, str) for item in values):
                    return tuple(values)
            nested = node.get("value")
            if isinstance(nested, dict):
                found = _extract_primary_response_allowed_values(nested)
                if found:
                    return found
        for value in node.values():
            found = _extract_primary_response_allowed_values(value)
            if found:
                return found
    elif isinstance(node, list):
        for value in node:
            found = _extract_primary_response_allowed_values(value)
            if found:
                return found
    return None


def discover_response_names(client: JsonRpcClient, experiment_path: str) -> tuple[str, ...]:
    """优先从 ``describe_target`` 的 Primary Response 读取响应顺序。"""
    try:
        data = client.call_tool("describe_target", {"path": experiment_path})
    except JsonRpcError:
        return EXPECTED_METRIC_COLUMNS
    names = _extract_primary_response_allowed_values(data)
    if names and set(names) == set(EXPECTED_METRIC_COLUMNS):
        return names
    return EXPECTED_METRIC_COLUMNS


def _scenarios_from_payload(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in ("scenarios", "items", "results"):
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
        if payload and all(isinstance(value, dict) for value in payload.values()):
            return [
                {"name": name, **value}
                for name, value in payload.items()
                if isinstance(value, dict)
            ]
    raise JsonRpcError(f"无法从 get_experiment_scenarios 解析场景: {payload!r}")


def _scenario_name(entry: Mapping[str, Any], index: int) -> str:
    for key in ("name", "scenarioName", "scenario"):
        value = entry.get(key)
        if isinstance(value, str) and value:
            return value
    path = entry.get("path")
    if isinstance(path, str) and path:
        return path.rstrip("/").rsplit("/", 1)[-1]
    return f"Scenario{index + 1}"


def _scenario_controls(entry: Mapping[str, Any]) -> dict[str, Any]:
    controls: dict[str, Any] = {}
    for container in ("controls", "controlValues", "control_values"):
        value = entry.get(container)
        if isinstance(value, dict):
            controls.update(value)
    for name in KNOWN_CONTROLS:
        if name in entry:
            controls[name] = entry[name]
    return controls


def _scenario_path(entry: Mapping[str, Any], experiment_path: str, name: str) -> str:
    path = entry.get("path")
    if isinstance(path, str) and path:
        return path
    return f"{experiment_path.rstrip('/')}/Scenarios/{name}"


def _replications(entry: Mapping[str, Any]) -> int:
    for key in ("replicationsRequired", "ReplicationsRequired", "replications"):
        value = entry.get(key)
        if value is not None:
            return max(1, _as_int(value, default=1))
    return 1


def _is_active(entry: Mapping[str, Any]) -> bool:
    for key in ("active", "Active"):
        if key in entry:
            return bool(entry[key])
    return True


def read_response_value(
    client: JsonRpcClient,
    scenario_path: str,
    response_name: str,
    replication_number: int,
) -> float:
    data = client.call_tool(
        "get_scenario_response_value_for_replication",
        {
            "scenarioPath": scenario_path,
            "responseName": response_name,
            "replicationNumber": int(replication_number),
        },
    )
    if isinstance(data, dict):
        if data.get("available") is False:
            raise JsonRpcError(
                f"响应不可用: {scenario_path} {response_name} replication={replication_number}"
            )
        if "value" in data:
            if data["value"] is None:
                raise JsonRpcError(f"响应为空: {scenario_path} {response_name}")
            return float(data["value"])
    return float(data)


@dataclass(frozen=True)
class ExperimentExport:
    experiment: str
    scenario: str
    replication_count: int
    rows: tuple[dict[str, Any], ...]


def collect_experiment_rows(
    client: JsonRpcClient,
    experiment_name: str,
    simio_model_path: str,
    response_names: tuple[str, ...],
    limit_scenarios: int | None = None,
    seed_base: int | None = None,
    seed_from_calendar_run: bool = False,
    label_from_scenario: bool = False,
    scenario_prefix: str | None = None,
    seed_offset: int = -1,
) -> ExperimentExport:
    """枚举一个实验的全部场景与 replication，读取 67 项响应。

    ``scenario_prefix`` 只保留名称以该前缀开头的场景（在 ``limit_scenarios``
    之前应用）；``label_from_scenario`` 让结果 ``scenario`` 取场景名而非实验名。
    """
    experiment_path = f"{simio_model_path.rstrip('/')}/Experiments/{experiment_name}"
    entries = [
        entry
        for entry in _scenarios_from_payload(
            client.call_tool("get_experiment_scenarios", {"path": experiment_path})
        )
        if _is_active(entry)
    ]
    named_entries = [
        (_scenario_name(entry, index), entry) for index, entry in enumerate(entries)
    ]
    if scenario_prefix:
        named_entries = [
            (name, entry) for name, entry in named_entries
            if name.startswith(scenario_prefix)
        ]
    if limit_scenarios is not None:
        named_entries = named_entries[: max(0, int(limit_scenarios))]

    rows: list[dict[str, Any]] = []
    replication_count = 0
    for position, (name, entry) in enumerate(named_entries):
        controls = _scenario_controls(entry)
        scenario_path = _scenario_path(entry, experiment_path, name)
        calendar_run = _as_int(
            _control(controls, "CalendarRun", position + 1),
            default=position + 1,
        )
        seed = resolve_seed(
            name, calendar_run, seed_base, seed_from_calendar_run, seed_offset
        )
        replications = _replications(entry)
        replication_count = max(replication_count, replications)
        for replication in range(1, replications + 1):
            values = {
                response: read_response_value(client, scenario_path, response, replication)
                for response in response_names
            }
            rows.append(
                build_result_row(
                    experiment_name,
                    seed,
                    calendar_run,
                    controls,
                    values,
                    scenario_label_override=name if label_from_scenario else None,
                )
            )

    return ExperimentExport(
        experiment=experiment_name,
        scenario=scenario_label(experiment_name),
        replication_count=replication_count,
        rows=tuple(rows),
    )


# ---------------------------------------------------------------------------
# 导出与 manifest
# ---------------------------------------------------------------------------


def _parse_experiments(value: str) -> tuple[str, ...]:
    experiments = tuple(item.strip() for item in value.split(",") if item.strip())
    if not experiments:
        raise argparse.ArgumentTypeError("--experiments 不能为空")
    return experiments


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="只读导出 Simio 修订版逐次结果与 manifest")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="Simio JSON-RPC 地址")
    parser.add_argument(
        "--experiments",
        type=_parse_experiments,
        default=DEFAULT_EXPERIMENTS,
        help="逗号分隔的实验名，例如 Revised_S1,Revised_ArbOffS1",
    )
    parser.add_argument("--output", type=Path, required=True, help="输出宽表 CSV")
    parser.add_argument("--manifest", type=Path, required=True, help="输出 manifest JSON")
    parser.add_argument("--mode", choices=("common", "independent", "extreme"), default="common")
    parser.add_argument(
        "--model",
        type=Path,
        default=DEFAULT_MODEL_FILE,
        help="修订版 .spfx 文件（用于 manifest SHA256）",
    )
    parser.add_argument(
        "--simio-model",
        default=DEFAULT_SIMIO_MODEL_PATH,
        help="Simio 中的模型路径，例如 /Project/DeFiPool",
    )
    parser.add_argument("--simio-version", default=SIMIO_VERSION)
    parser.add_argument(
        "--calendar-dir",
        type=Path,
        default=None,
        help="该模式四张日历 CSV 所在目录（默认 simio/run_pack/<mode>）",
    )
    parser.add_argument("--limit-scenarios", type=int, default=None, help="每实验仅导出前 N 个场景")
    parser.add_argument(
        "--scenario-prefix",
        default=None,
        help="只导出名称以此前缀开头的场景，例如极端值场景用 X",
    )
    parser.add_argument(
        "--label-from-scenario",
        action="store_true",
        help="结果 scenario 使用场景名，而不是去掉 Revised_ 前缀的实验名",
    )
    parser.add_argument(
        "--seed-base",
        type=int,
        default=None,
        help="独立日历 seed 标签基值（例如 20281026）",
    )
    parser.add_argument(
        "--seed-from-calendar-run",
        "--seed-from-run",
        dest="seed_from_calendar_run",
        action="store_true",
        help=(
            "按 RunID 重写 seed；common/independent 为 seed_base + (CalendarRun - 1)，"
            "extreme 为 seed_base + CalendarRun"
        ),
    )
    parser.add_argument("--operator", default=None, help="导出者（默认取系统用户名）")
    parser.add_argument("--timeout", type=float, default=120.0)
    return parser.parse_args(argv)


def _experiment_path(args: argparse.Namespace, experiment: str) -> str:
    return f"{args.simio_model.rstrip('/')}/Experiments/{experiment}"


def _calendar_metadata(calendar_dir: Path) -> tuple[str, dict[str, int]]:
    if not calendar_dir.is_dir():
        raise ValueError(f"日历目录不存在: {calendar_dir}")
    row_counts: dict[str, int] = {}
    for table in CALENDAR_TABLES:
        path = calendar_dir / f"{table}.csv"
        with path.open(encoding="utf-8-sig") as handle:
            row_counts[table] = sum(1 for _ in handle) - 1
    return calendar_set_sha256(calendar_dir), row_counts


def _display_model_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(_REPO_ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def export_results(
    args: argparse.Namespace,
    client: JsonRpcClient | None = None,
) -> tuple[Path, Path, dict[str, Any]]:
    """执行导出，返回 ``(csv_path, manifest_path, manifest)``。"""
    if args.seed_from_calendar_run and args.seed_base is None:
        raise ValueError("--seed-from-calendar-run 需要 --seed-base")
    if not args.model.is_file():
        raise ValueError(f"模型文件不存在: {args.model}")

    calendar_dir = (
        args.calendar_dir
        if args.calendar_dir is not None
        else RUN_PACK_DIR / str(args.mode)
    )
    calendar_sha256, input_table_row_counts = _calendar_metadata(calendar_dir)

    own_client = client is None
    rpc = client or JsonRpcClient(args.base_url, timeout=args.timeout)
    if own_client:
        rpc.initialize()

    response_names = discover_response_names(rpc, _experiment_path(args, args.experiments[0]))
    all_rows: list[dict[str, Any]] = []
    scenario_grid: list[str] = []
    replication_counts: dict[str, int] = {}
    for experiment in args.experiments:
        exported = collect_experiment_rows(
            rpc,
            experiment,
            args.simio_model,
            response_names,
            limit_scenarios=args.limit_scenarios,
            seed_base=args.seed_base,
            seed_from_calendar_run=bool(args.seed_from_calendar_run),
            label_from_scenario=bool(args.label_from_scenario),
            scenario_prefix=args.scenario_prefix,
            seed_offset=0 if args.mode == "extreme" else -1,
        )
        all_rows.extend(exported.rows)
        if args.label_from_scenario:
            labels = list(dict.fromkeys(row["scenario"] for row in exported.rows))
            scenario_grid.extend(labels)
            for label in labels:
                replication_counts[label] = sum(
                    1 for row in exported.rows if row["scenario"] == label
                )
        else:
            scenario_grid.append(exported.scenario)
            replication_counts[exported.scenario] = exported.replication_count

    frame = pd.DataFrame(all_rows, columns=list(EXPECTED_RESULT_COLUMNS))
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(output, index=False, encoding="utf-8-sig", lineterminator="\n")

    seed_base = (
        int(args.seed_base)
        if args.seed_base is not None
        else CALENDAR_SEED_BASES[
            CalendarSet.COMMON
            if args.mode == "common"
            else CalendarSet.SIMIO_INDEPENDENT
        ]
    )
    manifest: dict[str, Any] = {
        "spec_version": SPEC_VERSION,
        "model_file": _display_model_path(Path(args.model)),
        "model_sha256": sha256_file(args.model),
        "simio_version": args.simio_version,
        "calendar_mode": args.mode,
        "calendar_seed_base": seed_base,
        "calendar_set_sha256": calendar_sha256,
        "scenario_grid": scenario_grid,
        "replication_counts": replication_counts,
        "input_table_row_counts": input_table_row_counts,
        "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "operator": args.operator or getpass.getuser() or "unknown",
        "seed_semantics": SEED_SEMANTICS,
        "results_sha256": sha256_file(output),
        "results_rows": int(len(frame)),
    }
    manifest_path = Path(args.manifest)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return output, manifest_path, manifest


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    output, manifest_path, manifest = export_results(args)
    print(f"已导出 {manifest['results_rows']} 行: {output}")
    print(f"manifest: {manifest_path}")
    print(f"结果 SHA256: {manifest['results_sha256']}")
    print(f"日历集合 SHA256: {manifest['calendar_set_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
