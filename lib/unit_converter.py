"""
Unit converter for competitive analysis reports.

Handles conversion between raw units (million, billion, pct, etc.) and
human-readable Chinese display units (亿, 万, %, etc.).

Key invariants:
- Always preserves: raw_value, raw_unit, display_value, display_unit
- 1 billion = 10亿 (NOT 100亿)
- 1 million = 0.01亿 (NOT 0.1亿)
- 1 亿 = 100 million = 0.1 billion
- 1 万 = 10 thousand = 0.001 亿
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional, Union


@dataclass
class UnitConversion:
    """Result of a unit conversion with full provenance."""
    raw_value: Optional[float] = None
    raw_unit: str = ""
    display_value: str = ""
    display_unit: str = ""
    conversion_factor: float = 1.0
    conversion_note: str = ""

    def to_dict(self) -> dict:
        return {
            "raw_value": self.raw_value,
            "raw_unit": self.raw_unit,
            "display_value": self.display_value,
            "display_unit": self.display_unit,
            "conversion_factor": self.conversion_factor,
            "conversion_note": self.conversion_note,
        }


# ── Conversion constants ──
# 1 billion = 10 亿
BILLION_TO_YI = 10.0
# 1 million = 0.01 亿
MILLION_TO_YI = 0.01
# 1 亿 = 100 million
YI_TO_MILLION = 100.0
# 1 万 = 0.0001 亿
WAN_TO_YI = 0.0001
# 1 亿 = 10000 万
YI_TO_WAN = 10000.0
# 1 million = 100 万
MILLION_TO_WAN = 100.0
# 1 billion = 1000 million
BILLION_TO_MILLION = 1000.0


def convert_unit(raw_val, raw_unit: str = "", target_unit: str = "auto") -> UnitConversion:
    """
    Convert a raw value with unit to a human-readable display.

    Supported raw_unit patterns (case-insensitive):
    - billion_cny, billion_usd, billion_rmb → 亿元人民币 / 亿美元
    - million_mau, million_dau, million_users, million_downloads → 亿月活/亿日活/亿用户/亿下载
    - million → 百万
    - pct_yoy → 同比增长X%
    - pct → X%
    - wan, 万 → 万
    - yi, 亿 → 亿
    - yuan, cny, rmb → 元
    - usd, dollar → 美元

    Returns UnitConversion with raw_value, raw_unit, display_value, display_unit.
    Returns a UnitConversion with display_value="暂无可靠数据" if raw_val is None.
    """
    if raw_val is None:
        return UnitConversion(
            raw_value=None, raw_unit=raw_unit,
            display_value="暂无可靠数据", display_unit="",
            conversion_note="null_input"
        )

    try:
        v = float(raw_val)
    except (ValueError, TypeError):
        return UnitConversion(
            raw_value=None, raw_unit=raw_unit,
            display_value=str(raw_val), display_unit=raw_unit,
            conversion_note="unparseable_input"
        )

    unit_lower = str(raw_unit or "").lower().strip()

    # ── Billion CNY/RMB/USD → 亿 ──
    if "billion" in unit_lower:
        currency = "元"
        if "usd" in unit_lower or "dollar" in unit_lower:
            currency = "美元"
        elif "cny" in unit_lower or "rmb" in unit_lower or "yuan" in unit_lower:
            currency = "元"
        display_val = v * BILLION_TO_YI  # 1 billion = 10亿
        if display_val >= 10000:
            # Trillions
            return UnitConversion(
                raw_value=v, raw_unit=raw_unit,
                display_value=f"{display_val/10000:.1f}万亿{currency}",
                display_unit=f"万亿{currency}",
                conversion_factor=BILLION_TO_YI,
                conversion_note=f"billion→亿 (×{BILLION_TO_YI}), 亿→万亿 (÷10000)"
            )
        if display_val >= 1:
            return UnitConversion(
                raw_value=v, raw_unit=raw_unit,
                display_value=f"{display_val:.0f}亿{currency}",
                display_unit=f"亿{currency}",
                conversion_factor=BILLION_TO_YI,
                conversion_note=f"billion→亿 (×{BILLION_TO_YI})"
            )
        else:
            return UnitConversion(
                raw_value=v, raw_unit=raw_unit,
                display_value=f"{display_val*10000:.0f}万{currency}",
                display_unit=f"万{currency}",
                conversion_factor=BILLION_TO_YI,
                conversion_note=f"billion→亿 (×{BILLION_TO_YI}), 亿→万 (×10000)"
            )

    # ── Million MAU/DAU/users/downloads → 亿 ──
    if "million" in unit_lower:
        # Determine the metric type
        metric = ""
        if "mau" in unit_lower:
            metric = "月活用户"
        elif "dau" in unit_lower:
            metric = "日活用户"
        elif "download" in unit_lower:
            metric = "下载"
        elif "user" in unit_lower:
            metric = "用户"
        elif "install" in unit_lower:
            metric = "安装"

        if metric:
            display_val = v * MILLION_TO_YI  # 1 million = 0.01亿
            if display_val >= 1:
                return UnitConversion(
                    raw_value=v, raw_unit=raw_unit,
                    display_value=f"{display_val:.1f}亿{metric}",
                    display_unit=f"亿{metric}",
                    conversion_factor=MILLION_TO_YI,
                    conversion_note=f"million→亿 (×{MILLION_TO_YI})"
                )
            else:
                wan_val = v * MILLION_TO_WAN  # 1 million = 100万
                return UnitConversion(
                    raw_value=v, raw_unit=raw_unit,
                    display_value=f"{wan_val:.0f}万{metric}",
                    display_unit=f"万{metric}",
                    conversion_factor=MILLION_TO_WAN,
                    conversion_note=f"million→万 (×{MILLION_TO_WAN})"
                )
        else:
            # Generic million
            display_val = v * MILLION_TO_YI
            if display_val >= 1:
                return UnitConversion(
                    raw_value=v, raw_unit=raw_unit,
                    display_value=f"{display_val:.2f}亿",
                    display_unit="亿",
                    conversion_factor=MILLION_TO_YI,
                    conversion_note=f"million→亿 (×{MILLION_TO_YI})"
                )
            else:
                return UnitConversion(
                    raw_value=v, raw_unit=raw_unit,
                    display_value=f"{v:.0f}百万",
                    display_unit="百万",
                    conversion_factor=1.0,
                    conversion_note="million displayed as 百万"
                )

    # ── Percentage YoY ──
    if "pct_yoy" in unit_lower or "yoy_pct" in unit_lower:
        return UnitConversion(
            raw_value=v, raw_unit=raw_unit,
            display_value=f"同比增长{v:.1f}%",
            display_unit="同比增长%",
            conversion_factor=1.0,
            conversion_note="pct_yoy → 同比增长%"
        )

    # ── Percentage ──
    if "pct" in unit_lower or "percent" in unit_lower:
        return UnitConversion(
            raw_value=v, raw_unit=raw_unit,
            display_value=f"{v:.1f}%",
            display_unit="%",
            conversion_factor=1.0,
            conversion_note="pct → %"
        )

    # ── 万 ──
    if "wan" in unit_lower or "万" in unit_lower:
        yi_val = v * WAN_TO_YI
        if yi_val >= 1:
            return UnitConversion(
                raw_value=v, raw_unit=raw_unit,
                display_value=f"{yi_val:.2f}亿",
                display_unit="亿",
                conversion_factor=WAN_TO_YI,
                conversion_note=f"万→亿 (×{WAN_TO_YI})"
            )
        return UnitConversion(
            raw_value=v, raw_unit=raw_unit,
            display_value=f"{v:.0f}万",
            display_unit="万",
            conversion_factor=1.0,
            conversion_note="万 (no conversion needed)"
        )

    # ── 亿 ──
    if "yi" in unit_lower or "亿" in unit_lower:
        return UnitConversion(
            raw_value=v, raw_unit=raw_unit,
            display_value=f"{v:.2f}亿",
            display_unit="亿",
            conversion_factor=1.0,
            conversion_note="亿 (no conversion needed)"
        )

    # ── CNY/RMB/Yuan ──
    if any(t in unit_lower for t in ("cny", "rmb", "yuan", "元")):
        if v >= 1e8:
            return UnitConversion(
                raw_value=v, raw_unit=raw_unit,
                display_value=f"{v/1e8:.2f}亿元",
                display_unit="亿元",
                conversion_factor=1e-8,
                conversion_note="元→亿元 (÷1e8)"
            )
        elif v >= 1e4:
            return UnitConversion(
                raw_value=v, raw_unit=raw_unit,
                display_value=f"{v/1e4:.0f}万元",
                display_unit="万元",
                conversion_factor=1e-4,
                conversion_note="元→万元 (÷1e4)"
            )
        return UnitConversion(
            raw_value=v, raw_unit=raw_unit,
            display_value=f"{v:.0f}元",
            display_unit="元",
            conversion_factor=1.0,
            conversion_note="元 (no conversion needed)"
        )

    # ── USD ──
    if "usd" in unit_lower or "dollar" in unit_lower:
        if v >= 1e9:
            return UnitConversion(
                raw_value=v, raw_unit=raw_unit,
                display_value=f"{v/1e9:.2f}十亿美元",
                display_unit="十亿美元",
                conversion_factor=1e-9,
                conversion_note="dollar→十亿 (÷1e9)"
            )
        elif v >= 1e6:
            return UnitConversion(
                raw_value=v, raw_unit=raw_unit,
                display_value=f"{v/1e6:.0f}百万美元",
                display_unit="百万美元",
                conversion_factor=1e-6,
                conversion_note="dollar→百万 (÷1e6)"
            )
        return UnitConversion(
            raw_value=v, raw_unit=raw_unit,
            display_value=f"{v:.0f}美元",
            display_unit="美元",
            conversion_factor=1.0,
            conversion_note="美元 (no conversion needed)"
        )

    # ── Generic: preserve value, clean unit ──
    clean = unit_lower.replace("_", " ").strip()
    if clean:
        return UnitConversion(
            raw_value=v, raw_unit=raw_unit,
            display_value=f"{v:.1f} {clean}" if v != int(v) else f"{v:.0f} {clean}",
            display_unit=clean,
            conversion_factor=1.0,
            conversion_note="generic (no conversion)"
        )
    else:
        return UnitConversion(
            raw_value=v, raw_unit=raw_unit,
            display_value=f"{v:.1f}" if v != int(v) else f"{v:.0f}",
            display_unit="",
            conversion_factor=1.0,
            conversion_note="no unit (raw value only)"
        )


# ── Known-good conversion test table ──
KNOWN_CONVERSIONS = [
    # (raw_val, raw_unit, expected_display_value)
    (280, "billion_cny", "2800亿元"),
    (280, "billion_rmb", "2800亿元"),
    (950, "million_mau", "9.5亿月活用户"),
    (1500, "million_mau", "15.0亿月活用户"),
    (50, "million_mau", "5000万月活用户"),
    (500, "million_dau", "5.0亿日活用户"),
    (100, "million_users", "1.0亿用户"),
    (200, "million_downloads", "2.0亿下载"),
    (12.5, "pct_yoy", "同比增长12.5%"),
    (45.0, "pct", "45.0%"),
    (50000, "wan", "5.00亿"),
    (3000, "万", "3000万"),
    (3.5, "亿", "3.50亿"),
    (150000000, "yuan", "1.50亿元"),
    (50000000, "cny", "5000万元"),
    (1.2, "billion_usd", "12亿美元"),
    (100, "million", "1.00亿"),
    (5, "million", "5百万"),
    (None, "billion_cny", "暂无可靠数据"),
    (0, "pct", "0.0%"),
    (100000, "wan", "10.00亿"),
    (10000, "万", "1.00亿"),
    (None, None, "暂无可靠数据"),
]


def run_regression_tests() -> list[str]:
    """Run regression tests on known conversions. Returns list of failures."""
    failures = []
    for raw_val, raw_unit, expected in KNOWN_CONVERSIONS:
        result = convert_unit(raw_val, raw_unit)
        actual = result.display_value
        if actual != expected:
            failures.append(
                f"FAIL: convert({raw_val}, {raw_unit!r}) = {actual!r}, expected {expected!r}"
            )
    return failures
