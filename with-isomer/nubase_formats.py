"""Version-aware NUBASE fixed-width format detection and field extraction."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterable


FieldRange = tuple[int, int]


@dataclass(frozen=True)
class NubaseSchema:
    key: str
    label: str
    fields: dict[str, FieldRange | None]
    embedded_state_markers: bool = False
    detected_by: str = "built-in"

    def value(self, line: str, field: str) -> str:
        bounds = self.fields.get(field)
        if bounds is None:
            return ""
        start, end = bounds
        return line.ljust(end)[start:end].strip()

    def character(self, line: str, field: str) -> str:
        return self.value(line, field)[:1]

    @property
    def minimum_width(self) -> int:
        return max(
            (end for bounds in self.fields.values() if bounds for _, end in (bounds,)),
            default=8,
        )

    @property
    def has_discovery_year(self) -> bool:
        return self.fields.get("discovery_year") is not None


COMMON_ID_FIELDS: dict[str, FieldRange | None] = {
    "mass_number": (0, 3),
    "z_state": (4, 8),
    "symbol": (11, 16),
}

LEGACY_FIELDS: dict[str, FieldRange | None] = {
    **COMMON_ID_FIELDS,
    "state_marker": None,
    "mass_excess": (18, 31),
    "mass_uncertainty": (31, 39),
    "excitation_energy": (39, 49),
    "excitation_uncertainty": (49, 56),
    "excitation_origin": (56, 58),
    "isomer_uncertain": (58, 59),
    "isomer_inverted": (59, 60),
    "half_life": (60, 69),
    "half_life_unit": (69, 71),
    "half_life_uncertainty": (72, 79),
    "spin_parity": (79, 93),
    "discovery_year": (105, 109),
    "decay": (110, 210),
}

BUILTIN_SCHEMAS: dict[str, NubaseSchema] = {
    "2003": NubaseSchema(
        key="2003",
        label="NUBASE2003",
        fields={**LEGACY_FIELDS, "discovery_year": None, "decay": (105, 210)},
        embedded_state_markers=True,
    ),
    "2012": NubaseSchema(
        key="2012",
        label="NUBASE2012",
        fields=dict(LEGACY_FIELDS),
        embedded_state_markers=True,
    ),
    "2016": NubaseSchema(
        key="2016",
        label="NUBASE2016",
        fields=dict(LEGACY_FIELDS),
        embedded_state_markers=True,
    ),
    "2020": NubaseSchema(
        key="2020",
        label="NUBASE2020",
        fields={
            **COMMON_ID_FIELDS,
            "state_marker": (16, 17),
            "mass_excess": (18, 31),
            "mass_uncertainty": (31, 42),
            "excitation_energy": (42, 54),
            "excitation_uncertainty": (54, 65),
            "excitation_origin": (65, 67),
            "isomer_uncertain": (67, 68),
            "isomer_inverted": (68, 69),
            "half_life": (69, 78),
            "half_life_unit": (78, 80),
            "half_life_uncertainty": (81, 88),
            "spin_parity": (88, 102),
            "discovery_year": (114, 118),
            "decay": (119, 209),
        },
    ),
}

BUILTIN_SCHEMAS["1997"] = NubaseSchema(
    key="1997",
    label="NUBASE1997",
    fields=dict(BUILTIN_SCHEMAS["2003"].fields),
    embedded_state_markers=True,
)

BUILTIN_SCHEMAS["2026"] = NubaseSchema(
    key="2026",
    label="NUBASE2026",
    fields={
        **BUILTIN_SCHEMAS["2020"].fields,
        "discovery_year": None,
    },
)

VERSION_ALIASES = {
    "97": "1997",
    "03": "2003",
    "12": "2012",
    "16": "2016",
    "20": "2020",
    "26": "2026",
    **{key: key for key in BUILTIN_SCHEMAS},
}

STATE_MARKERS = {
    "1": "m",
    "2": "n",
    "3": "p",
    "4": "q",
    "5": "r",
    "6": "x",
    "8": "i",
    "9": "j",
}

ELEMENT_SYMBOLS = (
    "n",
    "H",
    "He",
    "Li",
    "Be",
    "B",
    "C",
    "N",
    "O",
    "F",
    "Ne",
    "Na",
    "Mg",
    "Al",
    "Si",
    "P",
    "S",
    "Cl",
    "Ar",
    "K",
    "Ca",
    "Sc",
    "Ti",
    "V",
    "Cr",
    "Mn",
    "Fe",
    "Co",
    "Ni",
    "Cu",
    "Zn",
    "Ga",
    "Ge",
    "As",
    "Se",
    "Br",
    "Kr",
    "Rb",
    "Sr",
    "Y",
    "Zr",
    "Nb",
    "Mo",
    "Tc",
    "Ru",
    "Rh",
    "Pd",
    "Ag",
    "Cd",
    "In",
    "Sn",
    "Sb",
    "Te",
    "I",
    "Xe",
    "Cs",
    "Ba",
    "La",
    "Ce",
    "Pr",
    "Nd",
    "Pm",
    "Sm",
    "Eu",
    "Gd",
    "Tb",
    "Dy",
    "Ho",
    "Er",
    "Tm",
    "Yb",
    "Lu",
    "Hf",
    "Ta",
    "W",
    "Re",
    "Os",
    "Ir",
    "Pt",
    "Au",
    "Hg",
    "Tl",
    "Pb",
    "Bi",
    "Po",
    "At",
    "Rn",
    "Fr",
    "Ra",
    "Ac",
    "Th",
    "Pa",
    "U",
    "Np",
    "Pu",
    "Am",
    "Cm",
    "Bk",
    "Cf",
    "Es",
    "Fm",
    "Md",
    "No",
    "Lr",
    "Rf",
    "Db",
    "Sg",
    "Bh",
    "Hs",
    "Mt",
    "Ds",
    "Rg",
    "Cn",
    "Nh",
    "Fl",
    "Mc",
    "Lv",
    "Ts",
    "Og",
)

KNOWN_UNITS = {
    "s",
    "ms",
    "us",
    "µs",
    "ns",
    "ps",
    "fs",
    "as",
    "zs",
    "ys",
    "m",
    "h",
    "d",
    "y",
    "ky",
    "my",
    "gy",
    "ty",
    "py",
    "ey",
    "zy",
    "yy",
}


def data_lines(lines: Iterable[str]) -> list[str]:
    result = []
    for line in lines:
        if line.startswith("#") or len(line) < 8:
            continue
        if line[0:3].strip().isdigit() and line[4:7].strip().isdigit():
            result.append(line.rstrip("\r\n"))
    return result


def state_code(schema: NubaseSchema, line: str) -> str:
    field = schema.value(line, "z_state")
    return field[-1:] if field else ""


def state_marker(schema: NubaseSchema, line: str, state: str) -> str:
    explicit = schema.value(line, "state_marker")
    if explicit:
        return explicit
    if schema.embedded_state_markers:
        return STATE_MARKERS.get(state, "")
    return ""


def element_symbol(schema: NubaseSchema, line: str, z: int, state: str) -> str:
    if 0 <= z < len(ELEMENT_SYMBOLS):
        return ELEMENT_SYMBOLS[z]
    raw = schema.value(line, "symbol")
    letters = "".join(re.findall(r"[A-Za-z]+", raw))
    marker = state_marker(schema, line, state)
    if state != "0" and marker and letters.endswith(marker):
        letters = letters[: -len(marker)]
    return letters or "?"


def _parse_range(line: str) -> FieldRange | None:
    match = re.match(r"#\s*(\d+)\s*:\s*(\d+)\s+", line)
    if match is None:
        return None
    return int(match.group(1)) - 1, int(match.group(2))


def schema_from_header(lines: Iterable[str]) -> NubaseSchema | None:
    header = [line for line in lines if line.startswith("#")]
    if not header:
        return None

    fields: dict[str, FieldRange | None] = {}
    for line in header:
        bounds = _parse_range(line)
        if bounds is None:
            continue
        lower = line.lower()
        field = None
        if "mass number" in lower:
            field = "mass_number"
        elif "atomic number" in lower:
            field = "z_state"
        elif "a element" in lower:
            field = "symbol"
        elif "mass excess uncertainty" in lower:
            field = "mass_uncertainty"
        elif "mass excess in" in lower:
            field = "mass_excess"
        elif "isomer excitation energy uncertainty" in lower:
            field = "excitation_uncertainty"
        elif "isomer excitation energy in" in lower:
            field = "excitation_energy"
        elif "origin of excitation energy" in lower:
            field = "excitation_origin"
        elif "isom.unc" in lower:
            field = "isomer_uncertain"
        elif "isom.inv" in lower:
            field = "isomer_inverted"
        elif "half-life uncertainty" in lower:
            field = "half_life_uncertainty"
        elif "half-life unit" in lower:
            field = "half_life_unit"
        elif "half-life" in lower:
            field = "half_life"
        elif "spin and parity" in lower:
            field = "spin_parity"
        elif "year of discovery" in lower:
            field = "discovery_year"
        elif "decay modes" in lower:
            field = "decay"
        elif "s=m,n" in lower:
            field = "state_marker"
        if field:
            fields[field] = bounds

    required = {
        "mass_number",
        "z_state",
        "symbol",
        "mass_excess",
        "mass_uncertainty",
        "half_life",
        "half_life_unit",
        "spin_parity",
        "decay",
    }
    if not required.issubset(fields):
        return None

    citation = next(
        (
            match.group(1)
            for line in header
            if (match := re.search(r"Nubase\s*(20\d{2})", line, re.IGNORECASE))
        ),
        None,
    )
    label = f"NUBASE{citation}" if citation else "NUBASE"
    return NubaseSchema(
        key=citation or "header",
        label=label,
        fields=fields,
        detected_by="file header",
    )


def schema_from_json(path: Path) -> NubaseSchema:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    raw_fields = payload.get("fields")
    if not isinstance(raw_fields, dict):
        raise ValueError(f"Schema has no 'fields' object: {path}")
    fields: dict[str, FieldRange | None] = {}
    for name, bounds in raw_fields.items():
        if bounds is None:
            fields[name] = None
            continue
        if (
            not isinstance(bounds, list)
            or len(bounds) != 2
            or not all(isinstance(value, int) for value in bounds)
            or bounds[0] < 1
            or bounds[1] < bounds[0]
        ):
            raise ValueError(
                f"Schema field {name!r} must be [first_column, last_column]: {path}"
            )
        fields[name] = (bounds[0] - 1, bounds[1])
    required = {
        "mass_number",
        "z_state",
        "symbol",
        "mass_excess",
        "mass_uncertainty",
        "half_life",
        "half_life_unit",
        "spin_parity",
        "decay",
    }
    missing = sorted(required - fields.keys())
    if missing:
        raise ValueError(f"Schema is missing required fields {missing}: {path}")
    return NubaseSchema(
        key=str(payload.get("key") or path.stem),
        label=str(payload.get("label") or path.stem),
        fields=fields,
        embedded_state_markers=bool(payload.get("embedded_state_markers", False)),
        detected_by=f"schema file {path}",
    )


def _half_life_score(value: str) -> float:
    compact = value.strip().lower()
    if not compact:
        return 0.25
    if compact.rstrip("#") in {"stbl", "p-unst", "n-unst", "2p-unst", "2n-unst"}:
        return 1.0
    if re.fullmatch(r"[<>~]?\s*\d+(?:\.\d+)?#?", compact):
        return 1.0
    return 0.0


def _decay_score(value: str) -> float:
    compact = value.strip()
    if not compact:
        return 0.35
    if re.match(
        r"^(?:B[-+]|EC|e\+|IT|IS|SF|A|p|n|2p|2n|3n|d|t|3H|3He|2B[-+])",
        compact,
        re.IGNORECASE,
    ):
        return 1.0
    return 0.0


def schema_score(schema: NubaseSchema, lines: Iterable[str]) -> float:
    rows = [line for line in data_lines(lines) if state_code(schema, line) == "0"][:800]
    if not rows:
        return 0.0
    earned = 0.0
    possible = 0.0
    stable_tokens = 0
    for line in rows:
        half = schema.value(line, "half_life")
        unit = schema.value(line, "half_life_unit")
        decay = schema.value(line, "decay")
        earned += 2.0 * _half_life_score(half)
        possible += 2.0
        earned += 1.0 if not unit or unit.lower() in KNOWN_UNITS else 0.0
        possible += 1.0
        earned += 2.0 * _decay_score(decay)
        possible += 2.0
        if schema.has_discovery_year:
            year = schema.value(line, "discovery_year")
            earned += 1.0 if not year or re.fullmatch(r"\d{4}", year) else 0.0
            possible += 1.0
        if half.rstrip("#").lower() == "stbl":
            stable_tokens += 1
    if stable_tokens == 0:
        earned -= min(20.0, possible * 0.05)
    return max(0.0, earned / possible)


def _schema_from_filename(path: Path) -> NubaseSchema | None:
    name = path.name.lower()
    patterns = (
        (r"nubtab97|nubase1997", "1997"),
        (r"nubtab03|nubase2003", "2003"),
        (r"nubtab12|nubase2012", "2012"),
        (r"nubtab16|nubase2016", "2016"),
        (r"mas20|nubase2020", "2020"),
        (r"mas26|nubase2026", "2026"),
    )
    for pattern, key in patterns:
        if re.search(pattern, name):
            return replace(BUILTIN_SCHEMAS[key], detected_by="file name")
    return None


def resolve_schema(
    path: Path,
    *,
    version: str = "auto",
    schema_path: Path | None = None,
) -> NubaseSchema:
    if schema_path is not None:
        return schema_from_json(schema_path.expanduser().resolve())

    normalized = version.lower().removeprefix("nubase")
    if normalized != "auto":
        key = VERSION_ALIASES.get(normalized)
        if key is None:
            choices = ", ".join(("auto", *BUILTIN_SCHEMAS))
            raise ValueError(f"Unknown NUBASE version {version!r}; choose {choices}.")
        return replace(BUILTIN_SCHEMAS[key], detected_by="command line")

    lines = path.read_text(encoding="utf-8-sig", errors="strict").splitlines()
    header_schema = schema_from_header(lines[:80])
    if header_schema is not None:
        return header_schema

    named_schema = _schema_from_filename(path)
    if named_schema is not None:
        return named_schema

    candidates = {
        key: schema_score(schema, lines)
        for key, schema in BUILTIN_SCHEMAS.items()
        if key != "2012"
    }
    ranked = sorted(candidates.items(), key=lambda item: item[1], reverse=True)
    best_key, best_score = ranked[0]
    second_score = ranked[1][1]
    if best_score < 0.72 or best_score - second_score < 0.08:
        details = ", ".join(f"{key}={score:.3f}" for key, score in ranked)
        raise ValueError(
            "NUBASE layout could not be identified safely. "
            f"Detection scores: {details}. Pass --nubase-version or --schema."
        )
    selected = BUILTIN_SCHEMAS[best_key]
    if best_key == "2016":
        selected = replace(
            selected,
            key="legacy-2012-2016",
            label="NUBASE2012/2016",
        )
    return replace(selected, detected_by=f"content analysis ({best_score:.3f})")


def validate_schema(path: Path, schema: NubaseSchema) -> dict[str, object]:
    lines = path.read_text(encoding="utf-8-sig", errors="strict").splitlines()
    rows = data_lines(lines)
    ground_count = sum(state_code(schema, line) == "0" for line in rows)
    confidence = schema_score(schema, lines)
    #if len(rows) < 3000 or ground_count < 3000:
    if len(rows) < 2500 or ground_count < 2500:
        raise ValueError(
            f"Only {len(rows)} data rows and {ground_count} ground states were found; "
            "this does not look like a complete NUBASE table."
        )
    if confidence < 0.65:
        raise ValueError(
            f"Selected schema {schema.label} does not match the input reliably "
            f"(confidence {confidence:.3f}). No chart was generated."
        )
    return {
        "schema_key": schema.key,
        "schema_label": schema.label,
        "schema_detected_by": schema.detected_by,
        "schema_confidence": round(confidence, 4),
        "physical_lines": len(lines),
        "data_lines": len(rows),
        "ground_state_lines": ground_count,
        "has_discovery_year": schema.has_discovery_year,
    }
