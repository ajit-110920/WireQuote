"""Electrical domain intelligence: spec parsing, synonyms, unit compatibility & conflict detection."""

from dataclasses import dataclass, field
from decimal import Decimal
import re
from typing import Any

from app.services.historical.extractor import extract_electrical_spec_tokens, normalize_unit
from app.services.historical.structured_parser import _LABOUR_KEYWORDS

# Canonical electrical terminology normalization & synonym mapping
_SYNONYM_MAP: dict[str, str] = {
    "cu": "copper",
    "al": "aluminium",
    "aluminum": "aluminium",
    "armd": "armoured",
    "arm": "armoured",
    "armored": "armoured",
    "unarmd": "unarmoured",
    "unarmored": "unarmoured",
    "flex": "flexible",
    "wire": "cable",
    "wires": "cable",
    "cables": "cable",
    "cabl": "cable",
    "cond": "conduit",
    "lt": "low_tension",
    "ht": "high_tension",
    "swg": "switchgear",
    "db": "distribution_board",
    "gi": "galvanized_iron",
    "ms": "mild_steel",
    "inst": "installation",
    "install": "installation",
    "fixing": "installation",
    "laying": "installation",
    "erection": "installation",
    "termination": "termination",
    "comm": "commissioning",
    "labor": "labour",
    "amps": "amp",
    "ampere": "amp",
    "amperes": "amp",
    "sqmm": "sqmm",
    "luminaire": "light",
    "luminaires": "light",
    "troffer": "light",
    "fixture": "light",
    "fixtures": "light",
    "watt": "w",
    "watts": "w",
}

_STOP_WORDS: set[str] = {
    "and",
    "or",
    "the",
    "for",
    "with",
    "of",
    "in",
    "to",
    "a",
    "an",
    "per",
    "as",
    "make",
    "grade",
    "type",
    "heavy",
    "duty",
    "standard",
    "approved",
    "complete",
    "work",
    "works",
    "supply",
}

_KNOWN_BRANDS: tuple[str, ...] = (
    "polycab",
    "havells",
    "finolex",
    "kei",
    "rr kabel",
    "rrkabel",
    "schneider",
    "legrand",
    "siemens",
    "abb",
    "l&t",
    "lauritz knudsen",
    "anchor",
    "crompton",
    "philips",
    "bajaj",
    "syska",
    "precision",
    "vishal",
    "hager",
)

# Mutually distinct electrical device families that should never high-confidence match across families
_DEVICE_FAMILIES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("point_wiring", re.compile(r"\bpoint\s+wiring\b", re.I)),
    ("cable_gland", re.compile(r"\bgland(?:s)?\b", re.I)),
    ("lug", re.compile(r"\blug(?:s)?\b", re.I)),
    ("mccb", re.compile(r"\bmccb\b", re.I)),
    ("rccb", re.compile(r"\b(?:rccb|elcb)\b", re.I)),
    ("rcbo", re.compile(r"\brcbo\b", re.I)),
    ("mcb", re.compile(r"\bmcb\b", re.I)),
    ("acb", re.compile(r"\bacb\b", re.I)),
    ("vcb", re.compile(r"\bvcb\b", re.I)),
    ("sfu", re.compile(r"\bsfu\b", re.I)),
    ("isolator", re.compile(r"\bisolator\b", re.I)),
    ("changeover", re.compile(r"\b(?:changeover|ats)\b", re.I)),
    ("distribution_board", re.compile(r"\b(?:distribution\s*board|spn\s*db|tpn\s*db|vtpn|\bdb\b)\b", re.I)),
    ("conduit", re.compile(r"\b(?:conduit|pvc\s*pipe|casing\s*caping)\b", re.I)),
    ("cable_tray", re.compile(r"\bcable\s*tray\b", re.I)),
    ("luminaire", re.compile(r"\b(?:led|batten|flood\s*light|highbay|troffer|luminaire|panel\s*light|light|fixture)\b", re.I)),
    ("cable", re.compile(r"\b(?:cable|wire|wiring|armoured|xlpe)\b", re.I)),
    ("earthing", re.compile(r"\b(?:earthing|earth\s*pit|chemical\s*earthing|gi\s*strip|copper\s*plate)\b", re.I)),
    ("panel", re.compile(r"\b(?:lt\s*panel|ht\s*panel|control\s*panel|distribution\s*panel|feeder\s*pillar|apfc|pcc|mcc|panel)\b", re.I)),
    ("switch_socket", re.compile(r"\b(?:socket|modular\s*switch|plug\s*top)\b", re.I)),
)

_CORE_SQMM_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*(?:core|cores|c)\s*(?:x|\*|\s)?\s*(\d+(?:\.\d+)?)\s*(?:sq\.?\s*mm|sqmm|mm²|mm2)\b",
    re.I,
)
_CORE_ONLY_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:core|cores|c)\b", re.I)
_SQMM_ONLY_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:sq\.?\s*mm|sqmm|mm²|mm2)\b", re.I)
_AMP_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:a|amp|amps|ampere|amperes)\b", re.I)
_KA_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*ka\b", re.I)
_VOLT_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(kv|v)\b", re.I)
_PHASE_1_RE = re.compile(r"\b(?:1\s*[-]?\s*phase|single\s*[-]?\s*phase|1ph|1φ)\b", re.I)
_PHASE_3_RE = re.compile(r"\b(?:3\s*[-]?\s*phase|three\s*[-]?\s*phase|3ph|3φ)\b", re.I)
_POLE_RE = re.compile(r"\b(?:([1-4])\s*(?:pole|poles|p)|(spn|tpn|sp|dp|tp|fp))\b", re.I)
_CURVE_RE = re.compile(r"\b(?:([BCD])\s*[-]?\s*curve|curve\s*([BCD]))\b", re.I)
_MODEL_TOKEN_RE = re.compile(r"\b([A-Z]{1,6}[-/]?\d{2,6}[A-Z0-9-]{0,6})\b")

_SUPPLY_KEYWORDS: tuple[str, ...] = (
    "supply",
    "provide",
    "providing",
    "cable",
    "wire",
    "mcb",
    "mccb",
    "rccb",
    "rcbo",
    "db",
    "distribution board",
    "conduit",
    "switch",
    "socket",
    "panel",
    "light",
    "earthing material",
    "copper",
    "aluminium",
)

_COMPATIBLE_UNIT_PAIRS: frozenset[tuple[str, str]] = frozenset(
    {
        ("Mtr", "Rmt"),
        ("Rmt", "Mtr"),
    }
)


def _format_decimal_clean(val: Decimal) -> str:
    norm = val.normalize()
    s = format(norm, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


def normalize_catalogue_text(text: str | None) -> str:
    """Canonicalize electrical abbreviations, mm² notation, phase notation, and spelling variants."""
    if not text:
        return ""
    s = text.lower().strip()
    s = s.replace("mm²", " sqmm ").replace("mm2", " sqmm ")
    s = re.sub(r"sq\.?\s*mm\b", " sqmm ", s)
    s = s.replace("×", " x ").replace("*", " x ").replace("φ", " phase ")
    s = re.sub(r"\b(\d+(?:\.\d+)?)\s*(c|core|cores)\s*x\s*(\d+(?:\.\d+)?)\s*sqmm\b", r"\1c \3 sqmm", s)
    s = re.sub(r"\b(\d+(?:\.\d+)?)(c|a|ka|kv|v|w|sqmm)\b", r"\1 \2", s)
    s = re.sub(r"\b(?:1|single)\s*[-]?\s*(?:phase|ph)\b", " 1_phase ", s)
    s = re.sub(r"\b(?:3|three)\s*[-]?\s*(?:phase|ph)\b", " 3_phase ", s)
    s = re.sub(r"[^a-z0-9_.]+", " ", s)
    tokens: list[str] = []
    for tok in s.split():
        mapped = _SYNONYM_MAP.get(tok, tok)
        tokens.append(mapped)
    return " ".join(tokens)


def tokenize_for_matching(text: str | None) -> list[str]:
    """Return meaningful canonical tokens (filtering generic boilerplate stopwords)."""
    norm = normalize_catalogue_text(text)
    if not norm:
        return []
    out: list[str] = []
    for tok in norm.split():
        if tok in _STOP_WORDS:
            continue
        out.append(tok)
    return out


def classify_query_intent(
    raw_text: str,
    preferred_item_type: str = "any",
) -> str:
    """Classify query intent as material, service, combined (supply + install), or unknown."""
    if preferred_item_type in {"material", "service"}:
        return preferred_item_type
    lowered = raw_text.lower()
    has_labour = any(kw in lowered for kw in _LABOUR_KEYWORDS)
    has_supply_word = "supply" in lowered or "providing" in lowered or "supply &" in lowered or "supply and" in lowered
    has_material_cue = any(kw in lowered for kw in _SUPPLY_KEYWORDS) or bool(
        _SQMM_ONLY_RE.search(lowered) or _AMP_RE.search(lowered) or _VOLT_RE.search(lowered)
    )
    if has_labour and (has_supply_word or ("with" in lowered and has_material_cue)):
        return "combined"
    if has_labour and not has_supply_word:
        return "service"
    if has_material_cue or _MODEL_TOKEN_RE.search(raw_text):
        return "material"
    return "unknown"


@dataclass(slots=True)
class ElectricalSpecProfile:
    core_count: Decimal | None = None
    cross_section_sqmm: Decimal | None = None
    current_rating_a: Decimal | None = None
    breaking_capacity_ka: Decimal | None = None
    voltage_v: Decimal | None = None
    wattage_w: Decimal | None = None
    poles: str | None = None
    device_family: str | None = None
    conductor_material: str | None = None
    insulation_armour: frozenset[str] = field(default_factory=frozenset)
    phase: str | None = None
    curve: str | None = None
    brand: str | None = None
    model_tokens: frozenset[str] = field(default_factory=frozenset)
    spec_tokens: frozenset[str] = field(default_factory=frozenset)

    def to_summary_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.core_count is not None:
            out["cores"] = _format_decimal_clean(self.core_count)
        if self.cross_section_sqmm is not None:
            out["cross_section_sqmm"] = _format_decimal_clean(self.cross_section_sqmm)
        if self.current_rating_a is not None:
            out["current_a"] = _format_decimal_clean(self.current_rating_a)
        if self.breaking_capacity_ka is not None:
            out["breaking_ka"] = _format_decimal_clean(self.breaking_capacity_ka)
        if self.voltage_v is not None:
            out["voltage_v"] = _format_decimal_clean(self.voltage_v)
        if self.wattage_w is not None:
            out["wattage_w"] = _format_decimal_clean(self.wattage_w)
        if self.poles:
            out["poles"] = self.poles
        if self.device_family:
            out["device_family"] = self.device_family
        if self.conductor_material:
            out["conductor"] = self.conductor_material
        if self.insulation_armour:
            out["insulation_armour"] = sorted(self.insulation_armour)
        if self.phase:
            out["phase"] = self.phase
        if self.curve:
            out["curve"] = self.curve
        if self.brand:
            out["brand"] = self.brand
        if self.model_tokens:
            out["model_tokens"] = sorted(self.model_tokens)
        return out


def extract_electrical_profile(
    text: str | None,
    *,
    explicit_brand: str | None = None,
    explicit_model: str | None = None,
    known_brands: set[str] | None = None,
) -> ElectricalSpecProfile:
    """Parse structured electrical ratings and keywords cleanly from raw text & optional fields."""
    combined = " ".join(part for part in (text or "", explicit_brand or "", explicit_model or "") if part).strip()
    if not combined:
        return ElectricalSpecProfile()

    normalized = combined.replace("mm²", " sqmm ").replace("mm2", " sqmm ")
    core_count: Decimal | None = None
    cross_section: Decimal | None = None

    m_cs = _CORE_SQMM_RE.search(normalized)
    if m_cs:
        core_count = Decimal(m_cs.group(1))
        cross_section = Decimal(m_cs.group(2))
    else:
        m_c = _CORE_ONLY_RE.search(normalized)
        if m_c:
            core_count = Decimal(m_c.group(1))
        m_s = _SQMM_ONLY_RE.search(normalized)
        if m_s:
            cross_section = Decimal(m_s.group(1))

    m_amp = _AMP_RE.search(normalized)
    current_rating = Decimal(m_amp.group(1)) if m_amp else None

    m_ka = _KA_RE.search(normalized)
    breaking_ka = Decimal(m_ka.group(1)) if m_ka else None

    voltage_v: Decimal | None = None
    m_v = _VOLT_RE.search(normalized)
    if m_v:
        val = Decimal(m_v.group(1))
        unit_v = m_v.group(2).lower()
        voltage_v = val * Decimal("1000") if unit_v == "kv" else val

    wattage_w: Decimal | None = None
    m_w = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:w|watt|watts)\b", normalized, re.I)
    if m_w:
        wattage_w = Decimal(m_w.group(1))

    poles: str | None = None
    m_p = _POLE_RE.search(normalized)
    if m_p:
        if m_p.group(1):
            poles = f"{m_p.group(1)}p"
        elif m_p.group(2):
            raw_p = m_p.group(2).lower()
            pole_aliases = {"sp": "1p", "dp": "2p", "tp": "3p", "fp": "4p", "spn": "spn", "tpn": "tpn"}
            poles = pole_aliases.get(raw_p, raw_p)

    device_family: str | None = None
    for fam, pat in _DEVICE_FAMILIES:
        if pat.search(normalized):
            device_family = fam
            break

    conductor: str | None = None
    if re.search(r"\b(?:copper|cu)\b", normalized, re.I):
        conductor = "copper"
    elif re.search(r"\b(?:aluminium|aluminum|al)\b", normalized, re.I):
        conductor = "aluminium"
    elif re.search(r"\b(?:gi|galvanized\s*iron)\b", normalized, re.I):
        conductor = "gi"

    ins_tokens: set[str] = set()
    for kw in ("xlpe", "pvc", "frls", "lszh", "hrfr", "flexible"):
        if re.search(rf"\b{kw}\b", normalized, re.I):
            ins_tokens.add(kw)
    if re.search(r"\bunarmou?red\b|\bunarmd\b", normalized, re.I):
        ins_tokens.add("unarmoured")
    elif re.search(r"\barmou?red\b|\barmd\b", normalized, re.I):
        ins_tokens.add("armoured")

    phase: str | None = None
    if _PHASE_1_RE.search(normalized):
        phase = "1_phase"
    elif _PHASE_3_RE.search(normalized):
        phase = "3_phase"

    m_curve = _CURVE_RE.search(normalized)
    curve = (m_curve.group(1) or m_curve.group(2)).upper() if m_curve else None

    brand: str | None = explicit_brand.strip().lower() if explicit_brand and explicit_brand.strip() else None
    if brand == "l&t" or brand == "lauritz knudsen":
        brand = "l&t"
    if brand == "rr kabel" or brand == "rrkabel":
        brand = "rr kabel"
    if not brand:
        brand_pool = set(_KNOWN_BRANDS)
        if known_brands:
            brand_pool.update(b.strip().lower() for b in known_brands if b.strip())
        low = normalized.lower()
        for b in sorted(brand_pool, key=len, reverse=True):
            if re.search(rf"\b{re.escape(b)}\b", low):
                brand = "rr kabel" if b == "rrkabel" else ("l&t" if b == "lauritz knudsen" else b)
                break

    models: set[str] = set()
    if explicit_model and explicit_model.strip():
        models.add(re.sub(r"[^A-Z0-9]", "", explicit_model.strip().upper()))
    # Collect explicit alphanumeric model/part tokens while ignoring plain electrical ratings like 16A, 4C, 2.5mm2
    rating_noise_re = re.compile(r"^(?:\d+(?:\.\d+)?(?:C|A|V|KV|KA|KW|KVA|HP|W|P|MM2|SQMM))$", re.I)
    for m_tok in _MODEL_TOKEN_RE.findall(combined.upper()):
        clean_m = re.sub(r"[^A-Z0-9]", "", m_tok)
        if len(clean_m) >= 3 and not rating_noise_re.match(clean_m):
            models.add(clean_m)

    # Ensure core/sqmm canonical token compatibility with extractor
    spec_toks = set(extract_electrical_spec_tokens(normalized.replace("sqmm", "sq mm")))
    if core_count is not None and cross_section is not None:
        c_str = _format_decimal_clean(core_count)
        s_str = _format_decimal_clean(cross_section)
        spec_toks.update({f"{c_str}c", f"{s_str}sqmm", f"{c_str}c_{s_str}sqmm"})
    elif cross_section is not None:
        spec_toks.add(f"{_format_decimal_clean(cross_section)}sqmm")

    return ElectricalSpecProfile(
        core_count=core_count,
        cross_section_sqmm=cross_section,
        current_rating_a=current_rating,
        breaking_capacity_ka=breaking_ka,
        voltage_v=voltage_v,
        wattage_w=wattage_w,
        poles=poles,
        device_family=device_family,
        conductor_material=conductor,
        insulation_armour=frozenset(ins_tokens),
        phase=phase,
        curve=curve,
        brand=brand,
        model_tokens=frozenset(models),
        spec_tokens=frozenset(spec_toks),
    )


@dataclass(slots=True)
class SpecComparisonResult:
    matched_specs: list[str]
    conflicting_specs: list[str]
    has_hard_conflict: bool
    bonus: float
    penalty: float


def compare_electrical_profiles(
    query: ElectricalSpecProfile,
    item: ElectricalSpecProfile,
) -> SpecComparisonResult:
    """Compare parsed electrical specs, awarding compatible matches and blocking conflicting ratings."""
    matched: list[str] = []
    conflicts: list[str] = []
    hard_conflict = False
    bonus = 0.0
    penalty = 0.0

    # 1. Cross section (1.5 vs 2.5 sq mm, 16 vs 25 sq mm)
    if query.cross_section_sqmm is not None and item.cross_section_sqmm is not None:
        if query.cross_section_sqmm == item.cross_section_sqmm:
            matched.append(f"{_format_decimal_clean(query.cross_section_sqmm)} sq mm")
            bonus += 0.12
        else:
            conflicts.append(
                f"Cross-section mismatch: requested {_format_decimal_clean(query.cross_section_sqmm)} sq mm, "
                f"catalogue is {_format_decimal_clean(item.cross_section_sqmm)} sq mm"
            )
            hard_conflict = True
            penalty += 0.45

    # 2. Core count (3C vs 4C)
    if query.core_count is not None and item.core_count is not None:
        if query.core_count == item.core_count:
            matched.append(f"{_format_decimal_clean(query.core_count)}C")
            bonus += 0.08
        else:
            conflicts.append(
                f"Core count mismatch: requested {_format_decimal_clean(query.core_count)}C, "
                f"catalogue is {_format_decimal_clean(item.core_count)}C"
            )
            hard_conflict = True
            penalty += 0.40

    # 3. Current rating (32A vs 63A)
    if query.current_rating_a is not None and item.current_rating_a is not None:
        if query.current_rating_a == item.current_rating_a:
            matched.append(f"{_format_decimal_clean(query.current_rating_a)}A")
            bonus += 0.12
        else:
            conflicts.append(
                f"Current rating mismatch: requested {_format_decimal_clean(query.current_rating_a)}A, "
                f"catalogue is {_format_decimal_clean(item.current_rating_a)}A"
            )
            hard_conflict = True
            penalty += 0.45

    # 4. Device family (MCB vs MCCB, etc.)
    if query.device_family is not None and item.device_family is not None:
        if query.device_family == item.device_family:
            matched.append(query.device_family.upper())
            bonus += 0.10
        else:
            conflicts.append(
                f"Device/item type mismatch: requested {query.device_family.upper()}, "
                f"catalogue is {item.device_family.upper()}"
            )
            hard_conflict = True
            penalty += 0.50

    # 5. Conductor material (Copper vs Aluminium)
    if query.conductor_material is not None and item.conductor_material is not None:
        if query.conductor_material == item.conductor_material:
            matched.append(query.conductor_material.title())
            bonus += 0.08
        else:
            conflicts.append(
                f"Conductor mismatch: requested {query.conductor_material.title()}, "
                f"catalogue is {item.conductor_material.title()}"
            )
            hard_conflict = True
            penalty += 0.45

    # 6. Phase (Single-phase vs Three-phase)
    if query.phase is not None and item.phase is not None:
        if query.phase == item.phase:
            matched.append("Single-phase" if query.phase == "1_phase" else "Three-phase")
            bonus += 0.08
        else:
            req_lbl = "Single-phase" if query.phase == "1_phase" else "Three-phase"
            cat_lbl = "Single-phase" if item.phase == "1_phase" else "Three-phase"
            conflicts.append(f"Phase mismatch: requested {req_lbl}, catalogue is {cat_lbl}")
            hard_conflict = True
            penalty += 0.45

    # 7. Poles (1P/2P/3P/4P/TPN)
    if query.poles is not None and item.poles is not None:
        if query.poles == item.poles:
            matched.append(query.poles.upper())
            bonus += 0.07
        elif {query.poles, item.poles} in ({"4p", "tpn"}, {"1p", "spn"}):
            # Closely related configurations: note difference without treating as totally unrelated
            conflicts.append(f"Pole configuration note: requested {query.poles.upper()}, catalogue is {item.poles.upper()}")
            penalty += 0.14
        else:
            conflicts.append(f"Pole count mismatch: requested {query.poles.upper()}, catalogue is {item.poles.upper()}")
            hard_conflict = True
            penalty += 0.35

    # 8. Voltage rating (1.1kV vs 11kV)
    if query.voltage_v is not None and item.voltage_v is not None:
        if query.voltage_v == item.voltage_v:
            matched.append(f"{_format_decimal_clean(query.voltage_v)}V")
            bonus += 0.06
        else:
            conflicts.append(
                f"Voltage mismatch: requested {_format_decimal_clean(query.voltage_v)}V, "
                f"catalogue is {_format_decimal_clean(item.voltage_v)}V"
            )
            hard_conflict = True
            penalty += 0.40

    # 8b. Wattage rating (20W vs 40W)
    if query.wattage_w is not None and item.wattage_w is not None:
        if query.wattage_w == item.wattage_w:
            matched.append(f"{_format_decimal_clean(query.wattage_w)}W")
            bonus += 0.08
        else:
            conflicts.append(
                f"Wattage mismatch: requested {_format_decimal_clean(query.wattage_w)}W, "
                f"catalogue is {_format_decimal_clean(item.wattage_w)}W"
            )
            hard_conflict = True
            penalty += 0.45

    # 9. Breaking capacity (6kA vs 10kA / 25kA)
    if query.breaking_capacity_ka is not None and item.breaking_capacity_ka is not None:
        if query.breaking_capacity_ka == item.breaking_capacity_ka:
            matched.append(f"{_format_decimal_clean(query.breaking_capacity_ka)}kA")
            bonus += 0.05
        else:
            conflicts.append(
                f"Breaking capacity mismatch: requested {_format_decimal_clean(query.breaking_capacity_ka)}kA, "
                f"catalogue is {_format_decimal_clean(item.breaking_capacity_ka)}kA"
            )
            hard_conflict = True
            penalty += 0.25

    # 10. Armoured vs Unarmoured + Insulation types
    if "armoured" in query.insulation_armour and "unarmoured" in item.insulation_armour:
        conflicts.append("Armouring mismatch: requested Armoured, catalogue is Unarmoured")
        hard_conflict = True
        penalty += 0.35
    elif "unarmoured" in query.insulation_armour and "armoured" in item.insulation_armour:
        conflicts.append("Armouring mismatch: requested Unarmoured, catalogue is Armoured")
        hard_conflict = True
        penalty += 0.35
    for shared_ins in sorted(query.insulation_armour & item.insulation_armour):
        matched.append(shared_ins.upper())
        bonus += 0.03

    # 11. MCB Curve
    if query.curve is not None and item.curve is not None:
        if query.curve == item.curve:
            matched.append(f"{query.curve}-curve")
            bonus += 0.04
        else:
            conflicts.append(f"Tripping curve mismatch: requested {query.curve}-curve, catalogue is {item.curve}-curve")
            penalty += 0.15

    # 12. Brand comparison
    if query.brand is not None and item.brand is not None:
        if query.brand == item.brand:
            matched.append(f"Brand: {item.brand.title()}")
            bonus += 0.08
        else:
            conflicts.append(f"Brand mismatch: requested {query.brand.title()}, catalogue is {item.brand.title()}")
            hard_conflict = True
            penalty += 0.30

    # 13. Model tokens comparison
    if query.model_tokens and item.model_tokens:
        overlap = query.model_tokens & item.model_tokens
        if overlap:
            matched.append(f"Model: {sorted(overlap)[0]}")
            bonus += 0.15
        else:
            conflicts.append(
                f"Model number mismatch: requested {', '.join(sorted(query.model_tokens))}, "
                f"catalogue is {', '.join(sorted(item.model_tokens))}"
            )
            penalty += 0.25

    return SpecComparisonResult(
        matched_specs=matched,
        conflicting_specs=conflicts,
        has_hard_conflict=hard_conflict,
        bonus=min(0.40, bonus),
        penalty=min(0.85, penalty),
    )


def evaluate_unit_compatibility(
    query_unit_raw: str | None,
    query_text: str,
    item_unit_symbol: str | None,
    item_unit_name: str | None,
) -> tuple[str | None, str, str | None]:
    """Normalize units and detect exact, compatible, or incompatible units."""
    parsed_q_unit = normalize_unit(query_unit_raw)
    if not parsed_q_unit:
        # Look for inline quantity-unit suffix at end/inside text like '100 Mtr' or '/ Nos'
        m_u = re.search(
            r"\b\d+(?:\.\d+)?\s*(nos\.?|pcs|pc|mtrs?|m|meters?|metres?|rmt|sets?|lots?|points?|pts|jobs?|box(?:es)?|kgs?)\b",
            query_text,
            re.I,
        )
        if m_u:
            parsed_q_unit = normalize_unit(m_u.group(1))

    cat_unit = normalize_unit(item_unit_symbol) or normalize_unit(item_unit_name)
    if not parsed_q_unit or not cat_unit:
        return parsed_q_unit, "unknown", None

    if parsed_q_unit == cat_unit:
        return parsed_q_unit, "exact", None
    if (parsed_q_unit, cat_unit) in _COMPATIBLE_UNIT_PAIRS:
        return (
            parsed_q_unit,
            "compatible",
            f"Compatible unit conversion check: requested {parsed_q_unit}, catalogue uses {cat_unit}.",
        )
    return (
        parsed_q_unit,
        "mismatch",
        f"Unit mismatch: requested {parsed_q_unit}, catalogue unit is {cat_unit}.",
    )
