#!/usr/bin/env python3
"""Unified CLI launcher for generating NUBASE nuclide charts (with/without isomers)."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

# 年份到具体数据文件的映射表
YEAR_FILE_MAP = {
    "1997": "nubtab97.asc",
    "2003": "nubtab03.txt",
    "2012": "nubtab12.asc",
    "2016": "nubtab16d.asc",
    "2020": "nubase_4.mas20.txt",
    "2026": "nubase.mas26.txt",
}

YEAR_ALIASES = {
    "97": "1997",
    "03": "2003",
    "12": "2012",
    "16": "2016",
    "20": "2020",
    "26": "2026",
    **{yr: yr for yr in YEAR_FILE_MAP},
}

MODE_ALIASES = {
    "with": "with-isomer",
    "with-isomer": "with-isomer",
    "isomer": "with-isomer",
    "without": "without-isomer",
    "without-isomer": "without-isomer",
    "gs": "without-isomer",
}


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate NUBASE nuclide chart by specifying year and isomer mode."
    )
    parser.add_argument(
        "year",
        choices=sorted(YEAR_ALIASES.keys()),
        help="NUBASE year (e.g., 1997, 2003, 2012, 2016, 2020, 2026 or 97, 03, 12, 16, 20, 26).",
    )
    parser.add_argument(
        "mode",
        choices=sorted(MODE_ALIASES.keys()),
        help="Chart mode: 'with-isomer' (or 'with') vs 'without-isomer' (or 'without').",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("output"),
        help="Output directory for generated SVG/PDF/PNG/CSV/JSON (default: ./output).",
    )
    parser.add_argument(
        "--no-csv",
        action="store_true",
        help="Skip generating the cleaned CSV file.",
    )
    parser.add_argument(
        "--no-stats",
        action="store_true",
        help="Skip generating the JSON stats file.",
    )
    args, extra_args = parser.parse_known_args()

    year = YEAR_ALIASES[args.year]
    mode_dir_name = MODE_ALIASES[args.mode]

    root_dir = Path(__file__).resolve().parent
    input_file = root_dir / "nubase-files" / YEAR_FILE_MAP[year]
    script_file = root_dir / mode_dir_name / "draw_nuclide_chart.py"

    if not input_file.is_file():
        print(f"Error: NUBASE data file not found: {input_file}", file=sys.stderr)
        return 2
    if not script_file.is_file():
        print(f"Error: Target script not found: {script_file}", file=sys.stderr)
        return 2

    out_dir = args.out_dir.expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    tag = f"nubase{year}_{mode_dir_name}"
    svg_out = out_dir / f"{tag}_chart.svg"

    cmd = [
        sys.executable,
        str(script_file),
        str(input_file),
        "--nubase-version",
        year,
        "--output",
        str(svg_out),
    ]
    if not args.no_csv:
        cmd.extend(["--csv", str(out_dir / f"{tag}_data.csv")])
    if not args.no_stats:
        cmd.extend(["--stats", str(out_dir / f"{tag}_stats.json")])

    # 透传额外参数（例如 --max-n、--max-z、--no-red-mass-markers 等）
    cmd.extend(extra_args)

    print(f"Running: {' '.join(cmd)}\n")
    result = subprocess.run(cmd)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
