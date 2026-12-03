"""生成 Simio 极端值运行包（X1–X10 四张表、scenarios.json 与 README）。

脚本只生成冻结的输入工件，不启动、不修改 Simio。边界场景独立归档，
不与主实验运行包混用。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC = _REPO_ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from defi_pool_simulator.extreme import (  # noqa: E402
    DEFAULT_EXTREME_PACK_DIR,
    write_extreme_pack,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="生成 T10a Simio 极端值运行包")
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_EXTREME_PACK_DIR,
        help="运行包输出目录（默认：simio/run_pack/extreme）",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    pack = write_extreme_pack(args.output)
    print(f"极端值运行包已生成: {pack.output_dir}")
    print(f"子场景数: {len(pack.scenarios)}")
    for name, count in pack.row_counts.items():
        print(f"{name}: {count} 行")
    print(f"scenarios.json SHA256: {pack.sha256['scenarios.json']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
