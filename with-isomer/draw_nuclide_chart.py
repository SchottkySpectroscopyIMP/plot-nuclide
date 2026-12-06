#!/usr/bin/env python3
"""Generate a continuous N-Z nuclide chart from a NUBASE2020 fixed-width file.

The visual language and in-cell information follow the 2025 vector reference
chart supplied by the Institute of Modern Physics.  The page layout is changed
to one continuous chart with neutron number N on the horizontal axis and proton
number Z on the vertical axis.

Only the Python standard library is required.
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Iterable
import shutil
import subprocess
import xml.etree.ElementTree as ET

from nubase_formats import (
    BUILTIN_SCHEMAS,
    NubaseSchema,
    element_symbol,
    resolve_schema,
    state_code,
    state_marker,
    validate_schema,
)


COLORS = {
    "stable": "#000000",
    "beta_minus": "#ebe3be",
    "beta_plus_ec": "#e19fbb",
    "alpha": "#ffb042",
    "spontaneous_fission": "#c1dc8d",
    "neutron": "#ff00ff",
    "proton": "#ff0000",
    "isomeric_transition": "#16852f",
    "unknown": "#e6e6e6",
}

LABELS = {
    "stable": "Stable nuclide",
    "beta_minus": "β⁻ decay",
    "beta_plus_ec": "β⁺ or EC decay",
    "alpha": "α decay",
    "spontaneous_fission": "Spontaneous fission",
    "neutron": "Neutron emission",
    "proton": "Proton emission",
    "isomeric_transition": "Isomeric transition",
    "unknown": "Decay mode uncertain",
}

MAGIC_NUMBERS = (2, 8, 20, 28, 50, 82, 126)

# Nine NUBASE2020 entries have several unresolved competing modes.  Their
# published colours cannot be inferred uniquely from the raw punctuation, so
# the exact reference-SVG decisions are recorded against the complete raw
# branch string.  A future evaluation with changed data will not trigger them.
REFERENCE_CATEGORY_OVERRIDES = {
    (104, "Sb", "B+=?;B+p<7;p<7;A ?"): "unknown",
    (140, "Ho", "p=?;B+ ?;B+p ?"): "unknown",
    (144, "Tm", "p=?;B+ ?"): "unknown",
    (153, "Yb", "B+=?;A ?;B+p=0.008 2"): "unknown",
    (151, "Lu", "p=?;B+=?"): "unknown",
    (153, "Lu", "A=?;B+ ?;p=0"): "unknown",
    (164, "Re", "A=?;B+ ?"): "unknown",
    (184, "Os", "IS=0.02 2;A ?;2B+ ?"): "alpha",
    (193, "Pb", "B+= ?"): "unknown",
}


@dataclass(frozen=True)
class Nuclide:
    A: int
    Z: int
    N: int
    state: str
    state_marker: str
    symbol: str
    mass_excess_raw: str
    mass_uncertainty_raw: str
    mass_estimated: bool
    excitation_energy_raw: str
    excitation_uncertainty_raw: str
    excitation_origin: str
    isomer_order_uncertain: bool
    isomer_order_inverted: bool
    half_life_value_raw: str
    half_life_unit: str
    half_life_uncertainty_raw: str
    spin_parity: str
    discovery_year: str
    decay_raw: str
    category: str

    @property
    def isotope(self) -> str:
        return f"{self.A}{self.symbol}"

    @property
    def stable(self) -> bool:
        return self.half_life_value_raw.rstrip("#").lower() == "stbl"

    @property
    def discovered_without_measured_mass(self) -> bool:
        if not self.mass_estimated:
            return False
        if self.discovery_year:
            return True
        #return bool(
        #    self.half_life_value_raw.strip() or self.half_life_uncertainty_raw.strip()
        #) 
        hl_val = self.half_life_value_raw.strip()
        hl_unc = self.half_life_uncertainty_raw.strip()
        has_measured_hl = bool(hl_val and not hl_val.endswith("#"))
        has_hl_limit = bool(hl_unc and not hl_unc.endswith("#"))
        return has_measured_hl or has_hl_limit

    @property
    def explicit_isomer(self) -> bool:
        return self.state in {"1", "2"} and self.state_marker in {"m", "n"}


def _xml(value: object) -> str:
    return html.escape(str(value), quote=True)


def _symbol(field: str) -> str:
    match = re.search(r"[A-Za-z]{1,3}", field)
    return match.group(0) if match else "?"


def split_branches(decay_raw: str) -> list[str]:
    return [branch.strip() for branch in decay_raw.split(";") if branch.strip()]


def branch_mode(branch: str) -> str:
    compact = branch.replace(" ", "")
    return re.split(r"[=~<>?]", compact, maxsplit=1)[0]


def classify_decay(half_life_value: str, decay_raw: str) -> str:
    if half_life_value.rstrip("#").lower() == "stbl":
        return "stable"

    radioactive = [
        branch for branch in split_branches(decay_raw) if branch_mode(branch).upper() != "IS"
    ]
    if not radioactive:
        return "unknown"

    first = radioactive[0]
    # NUBASE distinguishes an unspecified mode ("B- ?", no '=') from a known
    # mode whose intensity is unknown ("B-=?", with '=').  The reference chart
    # colours the latter by mode and renders the former grey.
    if "?" in first and "=" not in first:
        return "unknown"
    mode = branch_mode(first).upper()
    if mode.startswith("IT"):
        return "isomeric_transition"
    if re.match(r"^\d*B-", mode):
        return "beta_minus"
    if re.match(r"^\d*B\+", mode) or mode.startswith("EC"):
        return "beta_plus_ec"
    if mode == "A" or mode.startswith("A+"):
        return "alpha"
    if mode.startswith("SF"):
        return "spontaneous_fission"
    if re.fullmatch(r"\d*N", mode) or mode.startswith("N"):
        return "neutron"
    if re.fullmatch(r"\d*P", mode) or mode.startswith("P"):
        return "proton"
    return "unknown"


def resolved_category(
    A: int,
    symbol: str,
    half_life_value: str,
    decay_raw: str,
) -> str:
    return REFERENCE_CATEGORY_OVERRIDES.get(
        (A, symbol, decay_raw),
        classify_decay(half_life_value, decay_raw),
    )


def boundary_half_life(text: str) -> tuple[str, str] | None:
    """Split a NUBASE lifetime-only limit stored in the dT field.

    Some particle-unbound nuclides have no central half-life value.  NUBASE
    stores their complete limit, for example ``<410ns`` or ``~40ns``, in the
    nominal uncertainty field.  This is display data, not an uncertainty to be
    parenthesized.
    """

    match = re.fullmatch(
        r"\s*([<>~≤≥]\s*\d+(?:\.\d+)?#?)\s*([A-Za-zµμ]+)\s*",
        text,
    )
    if match is None:
        return None
    value = re.sub(r"\s+", "", match.group(1))
    return value, match.group(2)


def parse_line(
    line: str,
    *,
    include_non_ground: bool = False,
    schema: NubaseSchema = BUILTIN_SCHEMAS["2020"],
) -> Nuclide | None:
    if not line.strip() or line.startswith("#"):
        return None

    try:
        A = int(schema.value(line, "mass_number"))
        z_state = schema.value(line, "z_state")
        Z = int(z_state[:3])
    except ValueError:
        return None
    state = state_code(schema, line)
    if state != "0" and not include_non_ground:
        return None

    mass_excess = schema.value(line, "mass_excess")
    mass_uncertainty = schema.value(line, "mass_uncertainty")
    half_value = schema.value(line, "half_life")
    half_unit = schema.value(line, "half_life_unit")
    half_uncertainty = schema.value(line, "half_life_uncertainty")
    if not half_value and not half_unit:
        boundary = boundary_half_life(half_uncertainty)
        if boundary is not None:
            half_value, half_unit = boundary
            half_uncertainty = ""
    decay = schema.value(line, "decay")
    symbol = element_symbol(schema, line, Z, state)
    category = (
        resolved_category(A, symbol, half_value, decay)
        if schema.key == "2020"
        else classify_decay(half_value, decay)
    )
    return Nuclide(
        A=A,
        Z=Z,
        N=A - Z,
        state=state,
        state_marker=state_marker(schema, line, state),
        symbol=symbol,
        mass_excess_raw=mass_excess,
        mass_uncertainty_raw=mass_uncertainty,
        mass_estimated="#" in mass_excess or "#" in mass_uncertainty,
        excitation_energy_raw=schema.value(line, "excitation_energy"),
        excitation_uncertainty_raw=schema.value(line, "excitation_uncertainty"),
        excitation_origin=schema.value(line, "excitation_origin"),
        isomer_order_uncertain=schema.character(line, "isomer_uncertain") == "*",
        isomer_order_inverted=schema.character(line, "isomer_inverted") == "&",
        half_life_value_raw=half_value,
        half_life_unit=half_unit,
        half_life_uncertainty_raw=half_uncertainty,
        spin_parity=schema.value(line, "spin_parity"),
        discovery_year=schema.value(line, "discovery_year"),
        decay_raw=decay,
        category=category,
    )


def read_nubase(
    path: Path,
    *,
    schema: NubaseSchema | None = None,
) -> list[Nuclide]:
    schema = schema or resolve_schema(path)
    cells: dict[tuple[int, int], Nuclide] = {}
    with path.open("r", encoding="utf-8-sig", errors="strict") as source:
        for line_number, line in enumerate(source, start=1):
            record = parse_line(line.rstrip("\r\n"), schema=schema)
            if record is None:
                continue
            key = (record.N, record.Z)
            if key in cells:
                raise ValueError(
                    f"Duplicate ground state at N={record.N}, Z={record.Z} "
                    f"(input line {line_number})."
                )
            cells[key] = record
    records = sorted(cells.values(), key=lambda item: (item.Z, item.N))
    if len(records) < 2500:
        raise ValueError(
            f"Only {len(records)} ground states were parsed; this does not look "
            "like a complete NUBASE fixed-width file."
        )
    return records


def read_nubase_with_isomers(
    path: Path,
    *,
    schema: NubaseSchema | None = None,
) -> tuple[list[Nuclide], dict[tuple[int, int], tuple[Nuclide, ...]]]:
    """Read ground states plus unambiguous first/second isomers.

    NUBASE state codes 1/m and 2/n explicitly mean isomers.  Codes p/q/r/x
    are deliberately excluded from this first visual prototype because the
    format also uses them for levels and resonances.
    """

    schema = schema or resolve_schema(path)
    grounds: dict[tuple[int, int], Nuclide] = {}
    isomers: dict[tuple[int, int], list[Nuclide]] = {}
    explicit_isomer_candidates = 0
    with path.open("r", encoding="utf-8-sig", errors="strict") as source:
        for line_number, line in enumerate(source, start=1):
            record = parse_line(
                line.rstrip("\r\n"),
                include_non_ground=True,
                schema=schema,
            )
            if record is None:
                continue
            key = (record.N, record.Z)
            if record.state == "0":
                if key in grounds:
                    raise ValueError(
                        f"Duplicate ground state at N={record.N}, Z={record.Z} "
                        f"(input line {line_number})."
                    )
                grounds[key] = record
            elif record.state in {"1", "2"}:
                explicit_isomer_candidates += 1
                if record.explicit_isomer:
                    isomers.setdefault(key, []).append(record)

    records = sorted(grounds.values(), key=lambda item: (item.Z, item.N))
    if len(records) < 3000:
        raise ValueError(
            f"Only {len(records)} ground states were parsed; this does not look "
            "like a complete NUBASE fixed-width file."
        )
    orphaned = sorted(key for key in isomers if key not in grounds)
    if orphaned:
        raise ValueError(f"Explicit isomers without ground states: {orphaned[:5]}")
    parsed_isomers = sum(len(values) for values in isomers.values())
    if (
        explicit_isomer_candidates >= 100
        and parsed_isomers < explicit_isomer_candidates * 0.8
    ):
        raise ValueError(
            f"Only {parsed_isomers} of {explicit_isomer_candidates} state-1/state-2 "
            "records had recognizable m/n markers. The isomer schema is probably "
            "incompatible; no chart was generated."
        )
    ordered = {
        key: tuple(sorted(values, key=lambda item: int(item.state)))
        for key, values in isomers.items()
    }
    return records, ordered


def validate_ground_records(records: list[Nuclide]) -> dict[str, object]:
    counts = Counter(record.category for record in records)
    stable_count = counts.get("stable", 0)
    unknown_fraction = counts.get("unknown", 0) / len(records)
    if stable_count < 100 or unknown_fraction > 0.65:
        raise ValueError(
            "Parsed values failed plausibility checks "
            f"(stable={stable_count}, unknown={unknown_fraction:.1%}). "
            "The selected NUBASE schema is probably wrong; no chart was generated."
        )
    return {
        "validated_stable_records": stable_count,
        "validated_unknown_fraction": round(unknown_fraction, 4),
    }


def default_input() -> Path | None:
    candidates = (
        Path.cwd() / "nubase2020.txt",
        Path.cwd() / "nubase_4.mas20",
        Path(__file__).resolve().parent / "nubase2020.txt",
        Path.home() / "Desktop" / "nuclide-chart-materials" / "nubase2020.txt",
        Path.home() / "Desktop" / "nuclide-chart-materials" / "nubase_4.mas20",
    )
    return next((path for path in candidates if path.is_file()), None)


def _decimal_places(value: str) -> int:
    mantissa = value.lower().split("e", 1)[0]
    return len(mantissa.rsplit(".", 1)[1]) if "." in mantissa else 0


def parenthesized(value: str, uncertainty: str) -> str:
    value = value.strip()
    uncertainty = uncertainty.strip()
    if not value or not uncertainty:
        return value
    if any(character in uncertainty for character in "<>~#/+−"):
        return f"{value}({uncertainty})"
    try:
        uncertainty_decimal = Decimal(uncertainty)
        scaled = uncertainty_decimal * (Decimal(10) ** _decimal_places(value.rstrip("#")))
        if scaled == scaled.to_integral_value():
            digits = str(int(scaled))
        else:
            digits = format(uncertainty_decimal.normalize(), "f")
        return f"{value}({digits})"
    except (InvalidOperation, ValueError):
        return f"{value}({uncertainty})"


def parenthesized_branch(value: str, uncertainty_digits: str) -> str:
    """Format NUBASE branching-ratio uncertainty digits.

    Unlike the half-life uncertainty column, a BR uncertainty such as
    ``18.84 25`` already stores the parenthetical digits and must become
    ``18.84(25)`` without decimal rescaling.
    """

    value = value.strip()
    uncertainty_digits = uncertainty_digits.strip()
    return f"{value}({uncertainty_digits})" if uncertainty_digits else value


def mass_uncertainty_text(record: Nuclide) -> str:
    raw = record.mass_uncertainty_raw
    if not raw:
        return "unknownM"
    estimated = raw.endswith("#")
    numeric = raw.rstrip("#")
    try:
        rounded = Decimal(numeric).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        text = str(int(rounded))
    except InvalidOperation:
        text = numeric
    return f"{text}{'#' if estimated else ''} keV"


def mass_excess_text(record: Nuclide) -> str:
    """Return a compact complete mass excess for the SVG cell header."""

    value = record.mass_excess_raw
    if not value:
        return "unknownM"
    return parenthesized(value, record.mass_uncertainty_raw)


def excitation_text(record: Nuclide) -> str:
    value = record.excitation_energy_raw
    if not value:
        return "Ex unknown"
    formatted = parenthesized(value, record.excitation_uncertainty_raw)
    return f"Ex {formatted}"


def half_life_text(record: Nuclide) -> str:
    value = record.half_life_value_raw
    if not value:
        return "unknownT"
    if value.rstrip("#").lower() == "stbl":
        extra = record.half_life_uncertainty_raw
        return " ".join(part for part in ("stbl", extra) if part)
    formatted = parenthesized(value, record.half_life_uncertainty_raw)
    return " ".join(part for part in (formatted, record.half_life_unit) if part)


def _format_mode(mode: str) -> str:
    replacements = (
        ("2B-", "2β⁻"),
        ("B-", "β⁻"),
        ("B+", "β⁺"),
        ("A", "α"),
    )
    result = mode
    for source, target in replacements:
        if result.startswith(source):
            result = target + result[len(source) :]
            break
    return result


def _format_branch(branch: str) -> str:
    branch = " ".join(branch.split())
    if not branch:
        return ""
    if "=" not in branch:
        compact = branch.replace(" ", "")
        mode = branch_mode(compact)
        suffix = compact[len(mode) :]
        return f"{_format_mode(mode)}{suffix}"

    left, right = branch.split("=", 1)
    mode = _format_mode(left.strip())
    tokens = right.split()
    if not tokens:
        return f"{mode} ="
    value = tokens[0]
    uncertainty = tokens[1] if len(tokens) > 1 else ""
    formatted_value = parenthesized_branch(value, uncertainty)
    return f"{mode} = {formatted_value}"


def displayed_lines(record: Nuclide) -> tuple[str, str, list[str]]:
    """Return mass-error, half-life and at most two branch display lines."""

    mass = mass_uncertainty_text(record)
    half_life = half_life_text(record)
    branches = split_branches(record.decay_raw)

    # The reference merges "stbl" and "IS =" when isotopic abundance is the
    # only branch, leaving the abundance value on the final line.
    if record.stable and len(branches) == 1 and branch_mode(branches[0]).upper() == "IS":
        branch = branches[0]
        _, right = branch.split("=", 1)
        tokens = right.split()
        abundance = parenthesized_branch(
            tokens[0], tokens[1] if len(tokens) > 1 else ""
        )
        return mass, f"{half_life} IS =", [abundance]

    formatted = [_format_branch(branch) for branch in branches]
    formatted = [line for line in formatted if line]
    if len(formatted) > 2:
        formatted = formatted[:2]
        formatted[-1] += "..."
    return mass, half_life, formatted


def tooltip(record: Nuclide) -> str:
    mass = mass_uncertainty_text(record)
    half_life = half_life_text(record)
    branches = [
        _format_branch(branch)
        for branch in split_branches(record.decay_raw)
        if branch.strip()
    ]
    details = (
        record.isotope,
        f"Z={record.Z}, N={record.N}, A={record.A}",
        f"mass excess: {record.mass_excess_raw or 'unknown'} keV",
        f"mass uncertainty: {mass}",
        f"half-life: {half_life}",
        f"decay/abundance: {'; '.join(branches) if branches else 'unknown'}",
        f"spin/parity: {record.spin_parity or 'unknown'}",
        f"discovery: {record.discovery_year or 'unknown'}",
    )
    return "\n".join(details)


def cell_tooltip(record: Nuclide, isomers: Iterable[Nuclide]) -> str:
    sections = [tooltip(record)]
    for index, isomer in enumerate(isomers, start=1):
        branches = [_format_branch(branch) for branch in split_branches(isomer.decay_raw)]
        details = (
            f"isomer {index} ({isomer.state_marker or isomer.state})",
            f"excitation: {excitation_text(isomer)} keV"
            if isomer.excitation_energy_raw
            else "excitation: unknown",
            f"mass excess: {mass_excess_text(isomer)} keV",
            f"half-life: {half_life_text(isomer)}",
            f"decay: {'; '.join(branches) if branches else 'unknown'}",
            f"spin/parity: {isomer.spin_parity or 'unknown'}",
        )
        sections.append("\n".join(details))
    return "\n\n".join(sections)


def primary_branch_text(record: Nuclide) -> str:
    branches = [
        branch
        for branch in split_branches(record.decay_raw)
        if branch_mode(branch).upper() != "IS"
    ]
    return _format_branch(branches[0]) if branches else "unknown"


def category_foreground(category: str) -> str:
    return (
        "#ffffff"
        if category in {"stable", "neutron", "proton", "isomeric_transition"}
        else "#000000"
    )


def fitted_size(base: float, text: str, comfortable_length: int) -> float:
    if len(text) <= comfortable_length:
        return base
    return max(base * 0.62, base * comfortable_length / len(text))


def write_svg(
    records: Iterable[Nuclide],
    output: Path,
    *,
    isomers_by_key: dict[tuple[int, int], tuple[Nuclide, ...]] | None = None,
    dataset_name: str = "NUBASE2020",
    max_n: int = 190,
    max_z: int = 120,
    show_red_mass_markers: bool = True,
) -> dict[str, object]:
    records = [
        record for record in records if 0 <= record.N < max_n and 0 <= record.Z < max_z
    ]
    isomers_by_key = isomers_by_key or {}
    dataset_label = _xml(dataset_name.strip() or "NUBASE")
    counts = Counter(record.category for record in records)
    isomer_counts = Counter(
        isomer.category
        for record in records
        for isomer in isomers_by_key.get((record.N, record.Z), ())
    )
    legend_counts = counts + isomer_counts
    occupied_by_n: dict[int, list[int]] = {}
    occupied_by_z: dict[int, list[int]] = {}
    for record in records:
        occupied_by_n.setdefault(record.N, []).append(record.Z)
        occupied_by_z.setdefault(record.Z, []).append(record.N)

    cell = 58
    left = 260
    top = 170
    right = 110
    bottom = 230
    plot_width = max_n * cell
    plot_height = max_z * cell
    width = left + plot_width + right
    height = top + plot_height + bottom
    plot_bottom = top + plot_height

    definitions: list[str] = []
    body: list[str] = []

    for record in records:
        x = left + record.N * cell
        y = top + (max_z - record.Z - 1) * cell
        clip_id = f"clip-n{record.N}-z{record.Z}"
        definitions.append(
            f'<clipPath id="{clip_id}" clipPathUnits="userSpaceOnUse">'
            f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}"/></clipPath>'
        )

        background = COLORS[record.category]
        foreground = category_foreground(record.category)
        _, half_life, branches = displayed_lines(record)
        mass = mass_excess_text(record)
        cell_isomers = isomers_by_key.get((record.N, record.Z), ())
        body.append(
            f'<g class="nuclide category-{record.category}" '
            f'data-isomers="{len(cell_isomers)}" '
            f'data-a="{record.A}" data-z="{record.Z}" data-n="{record.N}">'
        )
        body.append(f"<title>{_xml(cell_tooltip(record, cell_isomers))}</title>")
        body.append(
            f'<rect class="cell" x="{x}" y="{y}" width="{cell}" height="{cell}" '
            f'fill="{background}"/>'
        )
        if cell_isomers:
            primary_isomer = cell_isomers[0]
            panel_y = y + cell * 0.43
            panel_width = cell * 0.50
            body.append(
                f'<rect class="isomer-panel category-{primary_isomer.category}" '
                f'x="{x}" y="{panel_y:.2f}" width="{panel_width:.2f}" '
                f'height="{cell * 0.57:.2f}" fill="{COLORS[primary_isomer.category]}"/>'
            )
            body.append(
                f'<line class="state-divider" x1="{x + panel_width:.2f}" '
                f'y1="{panel_y:.2f}" x2="{x + panel_width:.2f}" y2="{y + cell}"/>'
            )

        body.append(f'<g clip-path="url(#{clip_id})">')

        # Shared header: A, element symbol and the complete ground-state mass
        # excess. Z and N remain on the chart axes instead of being repeated.
        body.append(
            f'<text class="mass-number" fill="{foreground}" x="{x + cell * 0.08:.2f}" '
            f'y="{y + cell * 0.20:.2f}" font-size="{cell * 0.160:.2f}">'
            f'{record.A}</text>'
        )
        body.append(
            f'<text class="element" fill="{foreground}" x="{x + cell * 0.72:.2f}" '
            f'y="{y + cell * 0.31:.2f}" text-anchor="middle" '
            f'font-size="{cell * 0.360:.2f}">{_xml(record.symbol)}</text>'
        )
        body.append(
            f'<text class="mass-error" fill="{foreground}" x="{x + cell * 0.05:.2f}" '
            f'y="{y + cell * 0.40:.2f}" '
            f'font-size="{fitted_size(cell * 0.092, mass, 11):.2f}">'
            f'{_xml(mass)}</text>'
        )

        if cell_isomers:
            # The right lower half is the ground state. The left lower half
            # shows the lowest explicit isomer without an m/n label.
            ground_x = x + cell * 0.75
            body.append(
                f'<text class="half-life" fill="{foreground}" x="{ground_x:.2f}" '
                f'y="{y + cell * 0.62:.2f}" text-anchor="middle" '
                f'font-size="{fitted_size(cell * 0.090, half_life, 8):.2f}">'
                f'{_xml(half_life)}</text>'
            )
            ground_branches = branches[:2]
            positions = (0.80, 0.96) if len(ground_branches) > 1 else (0.90,)
            for line, position in zip(ground_branches, positions):
                body.append(
                    f'<text class="branch" fill="{foreground}" x="{ground_x:.2f}" '
                    f'y="{y + cell * position:.2f}" text-anchor="middle" '
                    f'font-size="{fitted_size(cell * 0.075, line, 8):.2f}">'
                    f'{_xml(line)}</text>'
                )

            primary_isomer = cell_isomers[0]
            isomer_foreground = category_foreground(primary_isomer.category)
            isomer_x = x + cell * 0.25
            body.append(
                f'<text class="isomer-marker" fill="{isomer_foreground}" '
                f'x="{x + cell * 0.04:.2f}" y="{y + cell * 0.52:.2f}" '
                f'font-size="{cell * 0.105:.2f}">'
                f'{_xml(primary_isomer.state_marker)}</text>'
            )
            isomer_lines = (
                half_life_text(primary_isomer),
                excitation_text(primary_isomer),
                primary_branch_text(primary_isomer),
            )
            for line, position in zip(isomer_lines, (0.63, 0.80, 0.96)):
                body.append(
                    f'<text class="isomer-text" fill="{isomer_foreground}" '
                    f'x="{isomer_x:.2f}" y="{y + cell * position:.2f}" '
                    f'text-anchor="middle" '
                    f'font-size="{fitted_size(cell * 0.115, line, 8):.2f}">'
                    f'{_xml(line)}</text>'
                )
            if len(cell_isomers) > 1:
                extra_markers = ",".join(
                    isomer.state_marker or isomer.state
                    for isomer in cell_isomers[1:]
                )
                body.append(
                    f'<text class="more-isomers" fill="{isomer_foreground}" '
                    f'x="{x + cell * 0.47:.2f}" y="{y + cell * 0.52:.2f}" '
                    f'text-anchor="end" font-size="{cell * 0.100:.2f}">'
                    f'+{len(cell_isomers) - 1}({_xml(extra_markers)})</text>'
                )
        else:
            body.append(
                f'<text class="half-life" fill="{foreground}" x="{x + cell / 2:.2f}" '
                f'y="{y + cell * 0.61:.2f}" text-anchor="middle" '
                f'font-size="{fitted_size(cell * 0.135, half_life, 11):.2f}">'
                f'{_xml(half_life)}</text>'
            )
            branch_positions = (0.89,) if len(branches) == 1 else (0.79, 0.96)
            for line, position in zip(branches[:2], branch_positions):
                body.append(
                    f'<text class="branch" fill="{foreground}" x="{x + cell / 2:.2f}" '
                    f'y="{y + cell * position:.2f}" text-anchor="middle" '
                    f'font-size="{fitted_size(cell * 0.108, line, 11):.2f}">'
                    f'{_xml(line)}</text>'
                )
        body.append("</g>")

        # Red upper-right triangle: discovered nuclide whose mass is a NUBASE
        # systematic estimate.  The optional blue-circle population is
        # deliberately omitted in this first-stage replica.
        if show_red_mass_markers and record.discovered_without_measured_mass:
            marker = cell * 0.16
            body.append(
                f'<path d="M {x + cell - marker:.2f} {y:.2f} '
                f'H {x + cell:.2f} V {y + marker:.2f} Z" fill="#ff0000"/>'
            )
        body.append(
            f'<rect class="cell-outline" x="{x}" y="{y}" '
            f'width="{cell}" height="{cell}"/>'
        )
        body.append("</g>")

    page: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" role="img" '
            'aria-labelledby="chart-title chart-description">'
        ),
        f'<title id="chart-title">The {dataset_label} continuous nuclear chart</title>',
        (
            '<desc id="chart-description">A continuous chart of ground-state '
            'nuclides and explicit m/n isomers with neutron number N on the '
            'horizontal axis and proton number Z on the vertical axis.</desc>'
        ),
        "<defs>",
        *definitions,
        "</defs>",
        "<style>",
        "text{font-family:'Times New Roman','Noto Serif','Microsoft YaHei',serif}",
        ".cell{stroke:none;shape-rendering:crispEdges}",
        ".cell-outline{fill:none;stroke:#808080;stroke-width:1.8;"
        "shape-rendering:crispEdges;pointer-events:none}",
        ".nuclide:hover .cell-outline{stroke:#005bbb;stroke-width:3}",
        ".state-divider{stroke:#808080;stroke-width:1.5;shape-rendering:crispEdges}",
        ".mass-number,.element,.mass-error,.half-life,.branch,.isomer-marker,.isomer-text,"
        ".more-isomers{font-weight:700}",
        ".grid{stroke:#c9caca;stroke-width:1;stroke-dasharray:8 8}",
        ".magic-boundary{stroke:#0068b7;stroke-width:2.6;stroke-dasharray:10 7;"
        "stroke-linecap:butt;fill:none;pointer-events:none}",
        ".perimeter-coordinate{fill:#595959;font-size:15px;font-weight:500}",
        ".perimeter-coordinate.magic-coordinate{fill:#00529b;font-weight:800}",
        ".axis{stroke:#222222;stroke-width:4}",
        "</style>",
        '<rect width="100%" height="100%" fill="#ffffff"/>',
    ]

    # Reference grid and N=Z diagonal.
    for n in range(0, max_n + 1, 10):
        x = left + n * cell
        page.append(
            f'<line class="grid" x1="{x}" y1="{top}" x2="{x}" y2="{plot_bottom}"/>'
        )
        if n < max_n:
            page.append(
                f'<text x="{x + cell / 2}" y="{plot_bottom + 42}" '
                f'text-anchor="middle" font-size="21">{n}</text>'
            )
    for z in range(0, max_z + 1, 10):
        y = top + (max_z - z) * cell
        page.append(
            f'<line class="grid" x1="{left}" y1="{y}" '
            f'x2="{left + plot_width}" y2="{y}"/>'
        )
        if z < max_z:
            page.append(
                f'<text x="{left - 22}" y="{y - cell / 2 + 7}" '
                f'text-anchor="end" font-size="21">{z}</text>'
            )

    diagonal_end = min(max_n, max_z)
    page.append(
        f'<line x1="{left}" y1="{plot_bottom}" '
        f'x2="{left + diagonal_end * cell}" '
        f'y2="{plot_bottom - diagonal_end * cell}" '
        'stroke="#999999" stroke-width="2" stroke-dasharray="9 7"/>'
    )
    page.extend(body)

    # Label each N column once below its occupied cells and each Z row once at
    # its left edge.  Magic-number labels are darker blue and bold.
    coordinate_gap = cell * 0.13
    coordinate_baseline = cell * 0.25
    for n, z_values in sorted(occupied_by_n.items()):
        bottom_z = min(z_values)
        x = left + (n + 0.5) * cell
        bottom_y = top + (max_z - bottom_z) * cell
        extra_class = " magic-coordinate" if n in MAGIC_NUMBERS else ""
        page.append(
            f'<text class="perimeter-coordinate{extra_class}" x="{x:.2f}" '
            f'y="{bottom_y + coordinate_baseline:.2f}" text-anchor="middle">{n}</text>'
        )

    for z, n_values in sorted(occupied_by_z.items()):
        left_n = min(n_values)
        y = top + (max_z - z - 0.5) * cell
        left_x = left + left_n * cell
        extra_class = " magic-coordinate" if z in MAGIC_NUMBERS else ""
        page.append(
            f'<text class="perimeter-coordinate{extra_class}" '
            f'x="{left_x - coordinate_gap:.2f}" y="{y + 5:.2f}" '
            f'text-anchor="end">{z}</text>'
        )

    # Enclose each occupied magic-number row or column with two blue dashed
    # boundaries.  Limiting them to occupied spans avoids crossing empty title
    # regions while keeping the lines on cell borders.
    for number in MAGIC_NUMBERS:
        z_values = occupied_by_n.get(number)
        if z_values:
            upper = top + (max_z - max(z_values) - 1) * cell
            lower = top + (max_z - min(z_values)) * cell
            left_boundary = left + number * cell
            right_boundary = left + (number + 1) * cell
            for x in (left_boundary, right_boundary):
                page.append(
                    f'<line class="magic-boundary" x1="{x}" y1="{upper}" '
                    f'x2="{x}" y2="{lower}"/>'
                )

        n_values = occupied_by_z.get(number)
        if n_values:
            start = left + min(n_values) * cell
            end = left + (max(n_values) + 1) * cell
            upper_boundary = top + (max_z - number - 1) * cell
            lower_boundary = top + (max_z - number) * cell
            for y in (upper_boundary, lower_boundary):
                page.append(
                    f'<line class="magic-boundary" x1="{start}" y1="{y}" '
                    f'x2="{end}" y2="{y}"/>'
                )

    # Title and legend sit in the naturally empty upper-left region.
    info_x = left + 34
    info_y = top + 44
    page.extend(
        [
            f'<text x="{info_x}" y="{info_y}" font-size="42" '
            'font-family="SimSun,serif" font-weight="700">'
            "原子核基本性质实验数据核素图</text>",
            f'<text x="{info_x}" y="{info_y + 50}" font-size="36" '
            'font-family="Times New Roman,serif" font-weight="700">'
            f"The {dataset_label} Nuclear Chart</text>",
            f'<text x="{info_x}" y="{info_y + 85}" font-size="18" fill="#555555">'
            f"Continuous N-Z layout · ground-state properties from {dataset_label}</text>",
        ]
    )
    legend_y = info_y + 125
    legend_order = (
        "stable",
        "beta_minus",
        "beta_plus_ec",
        "alpha",
        "spontaneous_fission",
        "neutron",
        "proton",
        "isomeric_transition",
        "unknown",
    )
    for index, category in enumerate(legend_order):
        column = index // 5
        row = index % 5
        x = info_x + column * 420
        y = legend_y + row * 40
        page.append(
            f'<rect x="{x}" y="{y}" width="26" height="26" '
            f'fill="{COLORS[category]}" stroke="#777777" stroke-width=".8"/>'
        )
        page.append(
            f'<text x="{x + 38}" y="{y + 20}" font-size="19">'
            f'{_xml(LABELS[category])} ({legend_counts.get(category, 0)})</text>'
        )
    marker_y = legend_y + 224
    red_count = sum(record.discovered_without_measured_mass for record in records)
    page.extend(
        [
            f'<path d="M {info_x} {marker_y} h 26 v 26 z" fill="#ff0000"/>',
            f'<text x="{info_x + 38}" y="{marker_y + 21}" font-size="19">'
            f'Discovered nuclide without measured mass ({red_count})</text>',
            f'<text x="{info_x}" y="{marker_y + 56}" font-size="17" fill="#555555">'
            "Blue lifetime-only markers intentionally omitted.</text>",
        ]
    )

    page.extend(
        [
            f'<line class="axis" x1="{left}" y1="{plot_bottom}" '
            f'x2="{left + plot_width}" y2="{plot_bottom}"/>',
            f'<line class="axis" x1="{left}" y1="{top}" x2="{left}" y2="{plot_bottom}"/>',
            f'<text x="{left + plot_width / 2}" y="{height - 55}" '
            'text-anchor="middle" font-size="34" font-weight="700">'
            "Neutron number, N</text>",
            f'<text x="68" y="{top + plot_height / 2}" text-anchor="middle" '
            f'font-size="34" font-weight="700" transform="rotate(-90 68 '
            f'{top + plot_height / 2})">Proton number, Z</text>',
            f'<text x="{left + plot_width}" y="{height - 18}" text-anchor="end" '
            'font-size="17" fill="#666666">'
            f"Source: {dataset_label} fixed-width evaluation</text>",
            "</svg>",
        ]
    )

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(page), encoding="utf-8")
    return {
        "source_records": len(records),
        "category_counts": dict(sorted(counts.items())),
        "explicit_isomer_records": sum(len(values) for values in isomers_by_key.values()),
        "nuclides_with_explicit_isomers": sum(
            bool(isomers_by_key.get((record.N, record.Z))) for record in records
        ),
        "isomer_category_counts": dict(sorted(isomer_counts.items())),
        "red_mass_markers": red_count if show_red_mass_markers else 0,
        "blue_lifetime_only_markers": 0,
        "max_n": max_n,
        "max_z": max_z,
        "svg_width": width,
        "svg_height": height,
    }

def convert_svg(svg_path: Path):
    pdf_path = svg_path.with_suffix(".pdf")
    png_path = svg_path.with_name(f"{svg_path.stem}_preview.png")

    print("\nProcessing vector image export...")

    # 解析 SVG 实际宽高像素（用于精确匹配单页尺寸，防止分页）
    try:
        tree = ET.parse(svg_path)
        root = tree.getroot()
        width_str = root.attrib.get("width", "11400")
        height_str = root.attrib.get("height", "7400")
        width_px = float(re.sub(r"[^\d.]", "", width_str) or 11400)
        height_px = float(re.sub(r"[^\d.]", "", height_str) or 7400)
    except Exception:
        width_px, height_px = 11400.0, 7400.0

    # -------------------------------------------------------------
    # 方案 1: Playwright (Chromium) - 带超时与挂起防护
    # -------------------------------------------------------------
    try:
        from playwright.sync_api import sync_playwright

        print("--> Attempting to render a single-page PDF/PND using Playwright (Please wait)...")
        with sync_playwright() as p:
            # 启动 headless 浏览器
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            
            page.set_viewport_size({"width": int(width_px), "height": int(height_px)})
            
            # 使用 domcontentloaded 加载，避免无期限挂起，设置 45 秒超时
            page.goto(
                svg_path.resolve().as_uri(), 
                wait_until="domcontentloaded", 
                timeout=45000
            )

            # 1. 导出高分辨率 PNG
            print("    Generating a PNG preview image...")
            page.screenshot(
                path=str(png_path.resolve()), 
                full_page=True, 
                timeout=45000
            )

            # 2. 导出 1:1 精确单页矢量 PDF (96 DPI 换算，0 边距)
            print("    Generating a single-page PDF...")
            page.pdf(
                path=str(pdf_path.resolve()),
                width=f"{width_px / 96.0}in",
                height=f"{height_px / 96.0}in",
                margin={"top": "0in", "right": "0in", "bottom": "0in", "left": "0in"},
                print_background=True,
                timeout=45000
            )
            browser.close()

            print(f"Created {pdf_path.resolve()}")
            print(f"Created {png_path.resolve()}")
            return
    except Exception as e:
        print(f"Playwright export failed or timed out ({e}); try falling back to Inkscape...")

    # -------------------------------------------------------------
    # 方案 2: Inkscape (跨平台系统命令行工具)
    # -------------------------------------------------------------
    inkscape_candidates = [
        shutil.which("inkscape"),
        r"C:\Program Files\Inkscape\bin\inkscape.exe",
        r"C:\Program Files (x86)\Inkscape\bin\inkscape.exe",
        "/Applications/Inkscape.app/Contents/MacOS/inkscape",
        "/usr/bin/inkscape",
        "/usr/local/bin/inkscape"
    ]
    inkscape = next((c for c in inkscape_candidates if c and Path(c).is_file()), None)

    if inkscape:
        try:
            print("--> Attempting to use Inkscape command-line...")
            res_pdf = subprocess.run([
                inkscape, str(svg_path.resolve()),
                "--export-area-drawing",
                f"--export-filename={pdf_path.resolve()}"
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90)

            res_png = subprocess.run([
                inkscape, str(svg_path.resolve()),
                f"--export-filename={png_path.resolve()}",
                "-w", str(int(width_px))
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90)

            if res_pdf.returncode == 0 and res_png.returncode == 0:
                print(f"Created {pdf_path.resolve()}")
                print(f"Created {png_path.resolve()}")
                return
        except Exception as e:
            print(f"Inkscape failed or timed out: {e}")

    # -------------------------------------------------------------
    # 兜底提示
    # -------------------------------------------------------------
    print("No chromium with playwright or inkscape founded. Cannot generate PDF/PNG.")


def write_csv(records: Iterable[Nuclide], output: Path) -> None:
    rows = list(records)
    output.parent.mkdir(parents=True, exist_ok=True)
    fields = list(asdict(rows[0]).keys()) + [
        "display_mass_excess",
        "display_mass_uncertainty",
        "display_half_life",
        "display_branches",
    ]
    with output.open("w", encoding="utf-8-sig", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=fields)
        writer.writeheader()
        for record in rows:
            mass, half_life, branches = displayed_lines(record)
            writer.writerow(
                {
                    **asdict(record),
                    "display_mass_excess": mass_excess_text(record),
                    "display_mass_uncertainty": mass,
                    "display_half_life": half_life,
                    "display_branches": " | ".join(branches),
                }
            )

def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        description=(
            "Draw a continuous N-Z chart using the current vector chart's "
            "in-cell content and colour conventions."
        )
    )
    result.add_argument(
        "input",
        nargs="?",
        type=Path,
        help="NUBASE2020 fixed-width file; auto-detected when omitted.",
    )
    result.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("nubase2020_continuous_chart.svg"),
        help="Output SVG path.",
    )
    result.add_argument("--csv", type=Path, help="Optional cleaned/display CSV.")
    result.add_argument("--stats", type=Path, help="Optional JSON statistics.")
    result.add_argument(
        "--dataset-name",
        help="Dataset label shown in the chart; defaults to the detected schema label.",
    )
    result.add_argument(
        "--nubase-version",
        default="auto",
        help="Input layout: auto, 1997, 2003, 2012, 2016, 2020, or 2026.",
    )
    result.add_argument(
        "--schema",
        type=Path,
        help="Optional JSON column schema; overrides --nubase-version.",
    )
    result.add_argument("--max-n", type=int, default=190)
    result.add_argument("--max-z", type=int, default=120)
    result.add_argument(
        "--no-red-mass-markers",
        action="store_true",
        help="Do not draw red triangles for discovered nuclides without measured masses.",
    )
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    source = args.input or default_input()
    if source is None:
        print(
            "NUBASE input was not found. Pass nubase2020.txt explicitly.",
            file=sys.stderr,
        )
        return 2
    source = source.expanduser().resolve()
    if not source.is_file():
        print(f"Input does not exist: {source}", file=sys.stderr)
        return 2

    try:
        schema = resolve_schema(
            source,
            version=args.nubase_version,
            schema_path=args.schema,
        )
        schema_stats = validate_schema(source, schema)
        records, isomers_by_key = read_nubase_with_isomers(source, schema=schema)
        record_validation = validate_ground_records(records)
        dataset_name = args.dataset_name or schema.label
        stats = {
            "input": str(source),
            "dataset_name": dataset_name,
            **schema_stats,
            **record_validation,
            **write_svg(
                records,
                args.output,
                isomers_by_key=isomers_by_key,
                dataset_name=dataset_name,
                max_n=args.max_n,
                max_z=args.max_z,
                show_red_mass_markers=not args.no_red_mass_markers,
            ),
        }
        if args.csv:
            write_csv(records, args.csv)
        if args.stats:
            args.stats.parent.mkdir(parents=True, exist_ok=True)
            args.stats.write_text(
                json.dumps(stats, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
    except (OSError, UnicodeError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    print(
        f"Parsed {len(records)} ground-state nuclides and "
        f"{sum(len(values) for values in isomers_by_key.values())} explicit "
        f"m/n isomers from {source} using {schema.label} ({schema.detected_by})"
    )
    print(f"Created {args.output.resolve()}")
    convert_svg(args.output.resolve())
    if args.csv:
        print(f"Created {args.csv.resolve()}")
    if args.stats:
        print(f"Created {args.stats.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
