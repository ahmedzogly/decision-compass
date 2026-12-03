"""Official policy report synthesizer and partial section editor for Decision Compass.

Builds a 7-block Ministry of Finance policy brief strictly from deterministic
Python outputs (`FiscalEngine`, `TemporalComparator`, `CausalEngine`), attaches
mandatory provenance tags and page citations, verifies every block with
`verify_report_numbers`, and logs generation/edits/alerts to `audit_log.jsonl`.
"""

from __future__ import annotations

import copy
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, Field

from engine.audit_trail import AuditTrail, ChainedAuditLogPath
from engine.causal_engine import CausalEngine
from engine.fiscal_engine import DEFAULT_AUDIT_LOG_PATH, DEFAULT_CONFIG_PATH, FiscalEngine
from engine.guardrail import verify_report_numbers
from engine.temporal_comparator import TemporalComparator
from rag.hybrid_retriever import DEFAULT_EXTRACTS_PATH

SECTION_ORDER: list[str] = [
    "executive_summary",
    "recent_developments",
    "temporal_comparison",
    "fiscal_implications",
    "scenarios",
    "knowledge_gaps",
    "recommendations",
]

SECTION_TITLES_AR: dict[str, str] = {
    "executive_summary": "الملخص التنفيذي",
    "recent_developments": "التطورات الجديدة",
    "temporal_comparison": "مقارنة التقديرات التاريخية (IMF 2024 مقابل 2026)",
    "fiscal_implications": "التداعيات على المالية العامة",
    "scenarios": "السيناريوهات (متفائل / أساسي / متشائم)",
    "knowledge_gaps": "الفجوات المعرفية والتعريفية",
    "recommendations": "التوصيات السياساتية",
}

VALID_EDIT_ACTIONS = {"shorten", "deepen", "custom_note"}


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _fmt_pct(value: float | int | None) -> str:
    """قرّب القيمة المئوية إلى خانتين عشريتين (مثال: 5.51% بدل 5.5066%)."""
    if value is None:
        return "غير متاح"
    return f"{float(value):.2f}%"


def _normalize_track(track: str) -> str:
    t = track.strip().lower()
    if t in ("oil", "oil_path", "oil_to_budget"):
        return "oil_to_budget"
    if t in ("rate", "rates", "rate_path", "rates_to_debt_service"):
        return "rates_to_debt_service"
    if t in ("both", "all"):
        return "both"
    raise ValueError(
        f"Unsupported report track '{track}'. Expected 'oil_to_budget', 'rates_to_debt_service', or 'both'."
    )


class ReportBlock(BaseModel):
    """Single independently editable block of the official policy report."""

    section_id: str
    title_ar: str
    content: str
    blocked: bool = False
    hallucination_flag: bool = False
    guardrail: dict[str, Any] = Field(default_factory=dict)
    last_edit_action: str | None = None
    last_user_note: str | None = None
    generation_mode: str | None = None
    llm_provider: str | None = None
    llm_model: str | None = None
    guardrail_retries: int = 0


class OfficialReport(BaseModel):
    """Full 7-block policy report state."""

    track: str
    generated_at: str
    mode: str = "deterministic_template"
    section_order: list[str] = Field(default_factory=lambda: list(SECTION_ORDER))
    sections: dict[str, ReportBlock]
    overall_guardrail_passed: bool
    overrides_applied: dict[str, Any] = Field(default_factory=dict)
    allowed_numbers: list[float] = Field(default_factory=list)
    grounded_context: dict[str, Any] = Field(default_factory=dict)


def read_audit_logs(
    audit_log_path: Path | str = DEFAULT_AUDIT_LOG_PATH,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Read the latest `limit` JSONL records from `audit_log.jsonl` (newest first)."""
    path = Path(audit_log_path)
    if not path.exists():
        return []
    lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    tail = lines[-max(1, limit) :]
    parsed: list[dict[str, Any]] = []
    for ln in reversed(tail):
        try:
            parsed.append(json.loads(ln))
        except json.JSONDecodeError:
            continue
    return parsed


class ReportSynthesizer:
    """Synthesizes and partially edits 7-block fiscal policy briefs with guardrail enforcement."""

    def __init__(
        self,
        config_path: Path | str = DEFAULT_CONFIG_PATH,
        extracts_path: Path | str = DEFAULT_EXTRACTS_PATH,
        audit_log_path: Path | str = DEFAULT_AUDIT_LOG_PATH,
        llm_client: Callable[[str, dict[str, Any]], str] | Any | None = None,
        tolerance: float = 0.05,
    ) -> None:
        self.config_path = Path(config_path)
        self.extracts_path = Path(extracts_path)
        self.audit_log_path = Path(audit_log_path)
        self.audit_trail = AuditTrail(self.audit_log_path)
        self.llm_client = llm_client
        self.tolerance = tolerance

        self.fiscal_engine = FiscalEngine(
            config_path=self.config_path,
            audit_log_path=self.audit_log_path,
        )
        self.fiscal_engine.audit_log_path = ChainedAuditLogPath(self.audit_log_path)
        self.causal_engine = CausalEngine(assumptions_path=self.config_path)
        self.temporal_comparator = TemporalComparator(assumptions_path=self.config_path)

    def _append_audit(self, record: dict[str, Any]) -> dict[str, Any]:
        entry = {"timestamp": datetime.now(timezone.utc).isoformat(), **record}
        return self.audit_trail.append(entry)

    def _build_grounded_context(
        self,
        canon_track: str,
        overrides: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], list[float]]:
        """Gather all deterministic outputs and assemble the exact allowed_numbers whitelist."""
        registry = self.fiscal_engine.get_assumptions_registry()
        tags = registry["provenance_tags"]
        base = registry["base_parameters"]
        elast = registry["elasticities"]

        ctx: dict[str, Any] = {
            "track": canon_track,
            "tags": tags,
            "overrides": overrides or {},
            "base": {
                k: v.get("value") if v.get("value") is not None else v.get("fallback_value")
                for k, v in base.items()
            },
            "elasticities": {k: v.get("value") for k, v in elast.items()},
        }
        # Apply user overrides onto displayed context values as well
        if overrides:
            for k, val in overrides.items():
                if k in ctx["base"]:
                    ctx["base"][k] = val
                if k in ctx["elasticities"]:
                    ctx["elasticities"][k] = val

        if canon_track in ("oil_to_budget", "both"):
            ctx["oil_scenarios"] = self.fiscal_engine.run_all_scenarios(
                "oil_to_budget", overrides=overrides
            )["scenarios"]
            ctx["oil_causal"] = self.causal_engine.trace_impact("سعر برنت العالمي", max_depth=4)
            ctx["oil_temporal"] = self.temporal_comparator.compare_estimates(
                issuer="IMF",
                indicator="fuel_subsidy_pct_gdp",
                target_year="2026/27",
                report_a="IMF Country Report 24/98 (2024-04)",
                report_b="IMF Country Report 26/69 (2026-02)",
            )

        if canon_track in ("rates_to_debt_service", "both"):
            ctx["rate_scenarios"] = self.fiscal_engine.run_all_scenarios(
                "rates_to_debt_service", overrides=overrides
            )["scenarios"]
            ctx["rate_causal"] = self.causal_engine.trace_impact(
                "الفائدة العالمية (SOFR/Fed)", max_depth=4
            )
            ctx["rate_temporal"] = self.temporal_comparator.compare_estimates(
                issuer="IMF",
                indicator="interest_pct_gdp",
                target_year="2026/27",
                report_a="IMF Country Report 24/98 (2024-04)",
                report_b="IMF Country Report 26/69 (2026-02)",
            )

        ctx["deficit_temporal"] = self.temporal_comparator.compare_estimates(
            issuer="IMF",
            indicator="overall_balance_pct_gdp",
            target_year="2026/27",
            report_a="IMF Country Report 24/98 (2024-04)",
            report_b="IMF Country Report 26/69 (2026-02)",
        )

        allowed_set: set[float] = set()

        def _collect_numbers(obj: Any) -> None:
            if isinstance(obj, bool) or obj is None:
                return
            if isinstance(obj, (int, float)):
                allowed_set.add(float(obj))
                allowed_set.add(abs(float(obj)))
            elif isinstance(obj, dict):
                for val in obj.values():
                    _collect_numbers(val)
            elif isinstance(obj, list):
                for item in obj:
                    _collect_numbers(item)

        _collect_numbers(ctx["base"])
        _collect_numbers(ctx["elasticities"])
        for key in (
            "oil_scenarios",
            "rate_scenarios",
            "oil_temporal",
            "rate_temporal",
            "deficit_temporal",
        ):
            if key in ctx:
                _collect_numbers(ctx[key])

        # Official document identifiers, fiscal year tokens, and verified structural shares
        # (2024/25, 2025/26, 2026/27, IMF 24/98, IMF 26/69, Section 5 pages 2, 3, 5, sheet 11, 14, 87% domestic interest share)
        metadata_tokens = [
            2024.0,
            2025.0,
            2026.0,
            2027.0,
            24.0,
            25.0,
            26.0,
            27.0,
            98.0,
            69.0,
            2.0,
            3.0,
            5.0,
            11.0,
            14.0,
            35.0,
            37.0,
            87.0,
        ]
        allowed_set.update(metadata_tokens)

        return ctx, sorted(allowed_set)

    def _render_template_section(
        self,
        section_id: str,
        ctx: dict[str, Any],
        style: str = "standard",
        user_note: str | None = None,
    ) -> str:
        """Deterministically render a single report block with inline provenance tags."""
        tags = ctx["tags"]
        t_off = tags["official"]
        t_py = tags["computed"]
        t_asm = tags["assumption"]
        track = ctx["track"]
        base = ctx["base"]
        elast = ctx["elasticities"]
        ytd = base["ytd_fy2627_jul_aug"]

        has_oil = track in ("oil_to_budget", "both")
        has_rate = track in ("rates_to_debt_service", "both")

        if section_id == "executive_summary":
            parts: list[str] = []
            if has_oil:
                oil_dn = ctx["oil_scenarios"]["downside"]
                oil_bl = ctx["oil_scenarios"]["baseline"]
                parts.append(
                    f"في مسار الطاقة لعام 2026/27، وبالمقارنة مع سعر برنت المرجعي في الموازنة البالغ "
                    f"{base['budget_brent_price']} دولار/برميل {t_off}، يضيف السيناريو الأساسي "
                    f"({oil_bl['brent_usd']} دولار {t_asm}) عبئاً صافياً على العجز قدره "
                    f"{oil_bl['delta_deficit']} مليار جنيه {t_py}، بينما يرفع السيناريو المتشائم "
                    f"({oil_dn['brent_usd']} دولار {t_asm}) العجز الكلي بمقدار "
                    f"{oil_dn['delta_deficit']} مليار جنيه {t_py} لتصل نسبته إلى "
                    f"{_fmt_pct(oil_dn['deficit_pct_gdp'])} من الناتج المحلي {t_py}."
                )
            if has_rate:
                rt_dn = ctx["rate_scenarios"]["downside"]
                parts.append(
                    f"وفي مسار الفائدة، يؤدي ارتفاع الفائدة العالمية إلى {_fmt_pct(rt_dn['global_rate_pct'])} {t_asm} "
                    f"مقابل {_fmt_pct(base['budget_reference_rate'])} {t_asm} إلى زيادة فاتورة الفوائد السنوية بمقدار "
                    f"{rt_dn['delta_interest']} مليار جنيه {t_py}، ما يرفع نسبة الفوائد إلى الإيرادات إلى "
                    f"{rt_dn['interest_to_revenue']} {t_py}."
                )
            if style == "shorten":
                short_parts: list[str] = []
                if has_oil:
                    oil_dn = ctx["oil_scenarios"]["downside"]
                    short_parts.append(
                        f"صدمة برنت عند {oil_dn['brent_usd']} دولار/برميل {t_asm} ترفع العجز "
                        f"بمقدار {oil_dn['delta_deficit']} مليار جنيه إلى "
                        f"{_fmt_pct(oil_dn['deficit_pct_gdp'])} من الناتج {t_py}."
                    )
                if has_rate:
                    rt_dn = ctx["rate_scenarios"]["downside"]
                    short_parts.append(
                        f"وصدمة الفائدة العالمية عند {_fmt_pct(rt_dn['global_rate_pct'])} {t_asm} تزيد "
                        f"الفوائد بمقدار {rt_dn['delta_interest']} مليار جنيه {t_py}."
                    )
                text = "ملخص وزاري: " + " ".join(short_parts)
            elif style == "deepen":
                text = (
                    " ".join(parts)
                    + f" يستند هذا التقييم إلى مستهدف عجز كلي معلن بنسبة {_fmt_pct(base['deficit_pct_gdp_target'])} من الناتج {t_off} "
                    f"وإجمالي إيرادات مقدرة بقيمة {base['total_revenue_budget']} مليار جنيه {t_asm}."
                )
            else:
                text = " ".join(parts)

        elif section_id == "recent_developments":
            base_text = (
                f"أظهرت البيانات الفعلية للفترة يوليو–أغسطس 2026/27 (جداول المالية العامة، ورقة 11) تحقيق إيرادات بقيمة "
                f"{ytd['revenue']} مليار جنيه {t_off} مقابل مصروفات بلغت {ytd['expenditure']} مليار جنيه {t_off}، "
                f"استحوذت مدفوعات الفوائد منها على {ytd['interest']} مليار جنيه {t_off} "
                f"(بنسبة فوائد إلى إيرادات قدرها {ytd['interest_to_revenue']} {t_off})، وسجل الرصيد الكلي "
                f"{ytd['overall_balance']} مليار جنيه {t_off} ({_fmt_pct(ytd['overall_balance_pct_gdp'])} من الناتج {t_off})."
            )
            if style == "shorten":
                text = (
                    f"سجل الأداء الفعلي في يوليو–أغسطس 2026/27 (ورقة 11) فوائد بقيمة {ytd['interest']} مليار جنيه {t_off} "
                    f"من أصل إيرادات قدرها {ytd['revenue']} مليار جنيه {t_off} وعجزاً كلياً بنسبة "
                    f"{_fmt_pct(ytd['overall_balance_pct_gdp'])} من الناتج {t_off}."
                )
            elif style == "deepen":
                text = (
                    base_text
                    + f" كما بلغ دين أجهزة الموازنة في يونيو 2025 (القسم الخامس، ص2) نحو {base['total_public_debt']} مليار جنيه {t_off}، "
                    f"موزعاً بين دين محلي بقيمة {base['debt_domestic']} مليار جنيه {t_off} ودين خارجي بقيمة "
                    f"{base['debt_external']} مليار جنيه {t_off} ({base['external_debt_usd_m']} مليون دولار، ص3 / مطبوع 35 {t_off}) "
                    f"بمتوسط عمر محفظة {base['avg_debt_life_years']} سنة (ص5 / مطبوع 37) {t_off}."
                )
            else:
                text = base_text

        elif section_id == "temporal_comparison":
            segs: list[str] = []
            def_cmp = ctx["deficit_temporal"]
            segs.append(
                f"راجع صندوق النقد الدولي تقديره للرصيد الكلي لقطاع الموازنة لعام 2026/27 من "
                f"{_fmt_pct(def_cmp['estimate_a'])} من الناتج في تقرير IMF 24/98 (ص{def_cmp['citation_a']['pdf_page']} PDF / "
                f"ص{def_cmp['citation_a']['printed_page']} مطبوع) {t_off} إلى {_fmt_pct(def_cmp['estimate_b'])} من الناتج في تقرير "
                f"IMF 26/69 (ص{def_cmp['citation_b']['pdf_page']} PDF / ص{def_cmp['citation_b']['printed_page']} مطبوع) {t_off}، "
                f"بفجوة زمنية قدرها {_fmt_pct(def_cmp['gap'])} نقطة مئوية {t_py}."
            )
            if has_oil:
                o_cmp = ctx["oil_temporal"]
                segs.append(
                    f"وفي بند دعم الوقود لعام 2026/27، انخفض تقدير الصندوق من {_fmt_pct(o_cmp['estimate_a'])} من الناتج "
                    f"(ص{o_cmp['citation_a']['pdf_page']} PDF) {t_off} إلى {_fmt_pct(o_cmp['estimate_b'])} من الناتج "
                    f"(ص{o_cmp['citation_b']['pdf_page']} PDF) {t_off} بفارق {_fmt_pct(o_cmp['gap'])} نقطة مئوية {t_py}."
                )
            if has_rate:
                r_cmp = ctx["rate_temporal"]
                segs.append(
                    f"في المقابل، ارتفع تقدير فاتورة الفوائد لعام 2026/27 من {_fmt_pct(r_cmp['estimate_a'])} من الناتج "
                    f"(ص{r_cmp['citation_a']['pdf_page']} PDF) {t_off} إلى {_fmt_pct(r_cmp['estimate_b'])} من الناتج "
                    f"(ص{r_cmp['citation_b']['pdf_page']} PDF) {t_off} بفجوة موجبة قدرها {_fmt_pct(r_cmp['gap'])} نقطة مئوية {t_py}."
                )
            text = segs[0] if style == "shorten" else " ".join(segs)

        elif section_id == "fiscal_implications":
            segs = []
            if has_oil:
                oil_dn = ctx["oil_scenarios"]["downside"]
                segs.append(
                    f"تنتقل صدمة أسعار النفط عبر حساسية دعم تبلغ {elast['oil_subsidy_per_usd']} مليار جنيه لكل دولار/برميل {t_asm} "
                    f"مقابل تعويض إيرادات بقيمة {elast['oil_revenue_offset_per_usd']} مليار جنيه لكل دولار {t_asm}؛ "
                    f"وبما أن مخصص دعم المواد البترولية في موازنة 2026/27 يبلغ {base['fuel_subsidy_budget']} مليار جنيه فقط {t_off} "
                    f"(مقارنة بـ {base['fuel_subsidy_prev_year']} مليار جنيه في 2025/26 {t_off})، فإن زيادة الدعم في السيناريو المتشائم "
                    f"({oil_dn['delta_subsidy']} مليار جنيه {t_py}) تتجاوز المخصص السنوي بأكمله عند تثبيت التمرير السعري عند {elast['pass_through_ratio']} {t_asm}."
                )
            if has_rate:
                rt_dn = ctx["rate_scenarios"]["downside"]
                segs.append(
                    f"وفي مسار خدمة الدين، حيث تشكل الفوائد المحلية 87% من إجمالي فوائد 2024/25 البالغة "
                    f"{base['interest_fy2425_actual']} مليار جنيه (ورقة 14) {t_off}، تنتقل الصدمة أساساً عبر القناة المحلية "
                    f"(معامل انتقال {elast['domestic_rate_beta_to_global']} {t_asm} وحصة إعادة تسعير سنوية {elast['domestic_repricing_share']} {t_asm}) "
                    f"مضيفة {rt_dn['delta_domestic']} مليار جنيه محلياً {t_py} و{rt_dn['delta_external']} مليار جنيه خارجياً {t_py}."
                )
            if style == "shorten":
                text = segs[0]
            elif style == "deepen":
                causal_extra: list[str] = []
                if has_oil:
                    n_oil = len(ctx["oil_causal"]["affected_nodes"])
                    # Keep text strictly free of ungrounded counts by describing named causal nodes
                    causal_extra.append(
                        "يمتد الأثر السببي لمسار الطاقة من سعر برنت العالمي وسعر الصرف إلى تكلفة الاستيراد ثم فاتورة الدعم فالمصروفات العامة والعجز الكلي."
                    )
                if has_rate:
                    causal_extra.append(
                        "ويمر المسار السببي للفائدة عبر عوائد أذون وسندات الخزانة المحلية وفوائد الدين الخارجي وصولاً إلى مدفوعات الفوائد ونسبتها للإيرادات."
                    )
                text = " ".join(segs + causal_extra)
            else:
                text = " ".join(segs)

        elif section_id == "scenarios":
            lines: list[str] = []
            if has_oil:
                u, b, d = (
                    ctx["oil_scenarios"]["upside"],
                    ctx["oil_scenarios"]["baseline"],
                    ctx["oil_scenarios"]["downside"],
                )
                lines.append(
                    f"مسار برنت: متفائل ({u['brent_usd']} دولار {t_asm}) يغير العجز بمقدار {u['delta_deficit']} مليار جنيه "
                    f"ليصبح {_fmt_pct(u['deficit_pct_gdp'])} من الناتج {t_py}؛ أساسي ({b['brent_usd']} دولار {t_asm}) يضيف "
                    f"{b['delta_deficit']} مليار جنيه ليبلغ العجز {_fmt_pct(b['deficit_pct_gdp'])} من الناتج {t_py}؛ "
                    f"متشائم ({d['brent_usd']} دولار {t_asm}) يضيف {d['delta_deficit']} مليار جنيه ليصل العجز إلى "
                    f"{_fmt_pct(d['deficit_pct_gdp'])} من الناتج {t_py}."
                )
            if has_rate:
                ru, rb, rd = (
                    ctx["rate_scenarios"]["upside"],
                    ctx["rate_scenarios"]["baseline"],
                    ctx["rate_scenarios"]["downside"],
                )
                lines.append(
                    f"مسار الفائدة العالمية: متفائل ({_fmt_pct(ru['global_rate_pct'])} {t_asm}) يخفض الفوائد بمقدار "
                    f"{ru['delta_interest']} مليار جنيه لتبلغ نسبتها للإيرادات {ru['interest_to_revenue']} {t_py}؛ "
                    f"أساسي ({_fmt_pct(rb['global_rate_pct'])} {t_asm}) يبقي التغير عند {rb['delta_interest']} مليار جنيه "
                    f"ونسبة الفوائد للإيرادات عند {rb['interest_to_revenue']} {t_py}؛ "
                    f"متشائم ({_fmt_pct(rd['global_rate_pct'])} {t_asm}) يرفع الفوائد بمقدار {rd['delta_interest']} مليار جنيه "
                    f"ونسبتها للإيرادات إلى {rd['interest_to_revenue']} {t_py}."
                )
            if style == "shorten" and has_oil:
                d = ctx["oil_scenarios"]["downside"]
                text = (
                    f"ملخص السيناريو المتشائم: عند برنت {d['brent_usd']} دولار {t_asm} يرتفع العجز بمقدار "
                    f"{d['delta_deficit']} مليار جنيه ليصل إلى {_fmt_pct(d['deficit_pct_gdp'])} من الناتج {t_py}."
                )
                if has_rate:
                    rd = ctx["rate_scenarios"]["downside"]
                    text += (
                        f" وعند فائدة عالمية {_fmt_pct(rd['global_rate_pct'])} {t_asm} تزيد الفوائد بمقدار "
                        f"{rd['delta_interest']} مليار جنيه {t_py}."
                    )
            else:
                text = " ".join(lines)

        elif section_id == "knowledge_gaps":
            gap_def = ctx["deficit_temporal"]["knowledge_gaps"][0]
            segs = [
                f"رُصدت فجوة تعريفية جوهرية بين تقدير الرصيد الكلي لقطاع الموازنة في IMF 26/69 البالغ "
                f"{_fmt_pct(gap_def['external_estimate'])} من الناتج (ص28 PDF) {t_off} ومستهدف البيان المالي المعلن عند "
                f"{_fmt_pct(gap_def['domestic_benchmark_value'])} من الناتج {t_off}، بفارق {_fmt_pct(gap_def['discrepancy_pp'])} نقطة مئوية {t_py} "
                "يرجع إلى اختلاف تغطية الجهات الموازنية وافتراضات الفوائد وسعر الصرف."
            ]
            if has_rate:
                segs.append(
                    f"كما لا تزال مدفوعات الفوائد المعتمدة لموازنة 2026/27 غير متوفرة في الجداول المستخرجة، "
                    f"لذا اعتُمد بديل مؤقت من موازنة 2025/26 بقيمة {base['interest_payments_proxy']} مليار جنيه {t_asm} "
                    f"ونسبة دين خارجي متغير بديلة قدرها {base['variable_rate_debt_share']} {t_asm}."
                )
            if has_oil and style == "deepen":
                gap_oil = ctx["oil_temporal"]["knowledge_gaps"][0]
                segs.append(
                    f"وفي دعم الوقود، يبلغ مخصص الموازنة المنسوب للناتج {_fmt_pct(gap_oil['domestic_benchmark_value'])} {t_py} "
                    f"مقابل تقدير الصندوق البالغ {_fmt_pct(gap_oil['external_estimate'])} من الناتج {t_off} (فارق {_fmt_pct(gap_oil['discrepancy_pp'])} نقطة مئوية {t_py})."
                )
            text = segs[0] if style == "shorten" else " ".join(segs)

        elif section_id == "recommendations":
            recs: list[str] = []
            if has_oil:
                recs.append(
                    f"تفعيل تحوط سعري ومالي لمخصص دعم الوقود البالغ {base['fuel_subsidy_budget']} مليار جنيه {t_off} "
                    f"ومعايرة معامل الحساسية ({elast['oil_subsidy_per_usd']} مليار جنيه/دولار {t_asm}) من بيانات التنفيذ الشهري."
                )
            if has_rate:
                recs.append(
                    f"إطالة متوسط عمر محفظة الدين المحلي تدريجياً فوق المستوى الحالي البالغ {base['avg_debt_life_years']} سنة {t_off} "
                    f"لخفض شريحة إعادة التسعير السنوية ({elast['domestic_repricing_share']} {t_asm}) وتقليص حساسية الموازنة للصدمات النقدية."
                )
            recs.append(
                f"تحديث سجل الافتراضات فور صدور البيان المالي التفصيلي لعام 2026/27 ومطابقة تعريف عجز الموازنة المستهدف "
                f"({_fmt_pct(base['deficit_pct_gdp_target'])} من الناتج {t_off}) مع جداول المراجعة الدورية لصندوق النقد."
            )
            text = recs[0] if style == "shorten" else " ".join(recs)
        else:
            raise ValueError(f"Unknown section_id '{section_id}'.")

        if user_note:
            text = f"{text}\nملاحظة توجيهية محررة: {user_note.strip()}"

        return text

    def _draft_section_text(
        self,
        section_id: str,
        ctx: dict[str, Any],
        style: str = "standard",
        user_note: str | None = None,
    ) -> str:
        """Use `llm_client` if configured; otherwise run Deterministic Template Mode."""
        if self.llm_client is not None:
            payload = {
                "section_id": section_id,
                "style": style,
                "user_note": user_note,
                "context": ctx,
            }
            if callable(self.llm_client):
                return str(self.llm_client(section_id, payload))
            if hasattr(self.llm_client, "generate"):
                return str(self.llm_client.generate(section_id=section_id, **payload))
        return self._render_template_section(
            section_id=section_id,
            ctx=ctx,
            style=style,
            user_note=user_note,
        )

    def _build_verified_block(
        self,
        section_id: str,
        draft_text: str,
        allowed_numbers: list[float],
        edit_action: str | None = None,
        user_note: str | None = None,
        generation_mode: str | None = None,
        llm_provider: str | None = None,
        llm_model: str | None = None,
        guardrail_retries: int = 0,
    ) -> ReportBlock:
        """Run `verify_report_numbers` on `draft_text`; block and log if ungrounded numbers appear."""
        check = verify_report_numbers(
            generated_text=draft_text,
            allowed_numbers=allowed_numbers,
            tolerance=self.tolerance,
        )
        hallucinated = bool(check["hallucination_flag"])
        if hallucinated:
            self._append_audit(
                {
                    "action": "guardrail_block_alert",
                    "section_id": section_id,
                    "edit_action": edit_action,
                    "hallucination_flag": True,
                    "ungrounded_numbers": check["ungrounded_numbers"],
                    "polarity_violation": check["polarity_violation"],
                    "polarity_errors": check["polarity_errors"],
                    "polarity_unchecked": check["polarity_unchecked"],
                }
            )
            block_reason = (
                "تعارض اتجاهي: " + "؛ ".join(check["polarity_errors"])
                if check["polarity_violation"]
                else "رصد أرقام غير موثقة في المسودة"
            )
            final_content = (
                f"[تم حجب القسم '{SECTION_TITLES_AR[section_id]}' بواسطة أداة التحقق الحتمي (Guardrail) "
                f"بسبب {block_reason}]"
            )
        else:
            final_content = draft_text

        return ReportBlock(
            section_id=section_id,
            title_ar=SECTION_TITLES_AR[section_id],
            content=final_content,
            blocked=hallucinated,
            hallucination_flag=hallucinated,
            guardrail=check,
            last_edit_action=edit_action,
            last_user_note=user_note,
            generation_mode=generation_mode,
            llm_provider=llm_provider,
            llm_model=llm_model,
            guardrail_retries=guardrail_retries,
        )

    def generate_report(
        self,
        track: str = "both",
        overrides: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Generate the full 7-block official policy report and run Guardrail on every block."""
        canon_track = _normalize_track(track)
        ctx, allowed_numbers = self._build_grounded_context(canon_track, overrides=overrides)

        sections: dict[str, ReportBlock] = {}
        for sec_id in SECTION_ORDER:
            draft = self._draft_section_text(section_id=sec_id, ctx=ctx, style="standard")
            sections[sec_id] = self._build_verified_block(
                section_id=sec_id,
                draft_text=draft,
                allowed_numbers=allowed_numbers,
            )

        overall_ok = all(not blk.hallucination_flag for blk in sections.values())
        has_report_llm = callable(self.llm_client) or hasattr(self.llm_client, "generate")
        mode = "llm_assisted" if has_report_llm else "deterministic_template"

        report = OfficialReport(
            track=canon_track,
            generated_at=datetime.now(timezone.utc).isoformat(),
            mode=mode,
            section_order=list(SECTION_ORDER),
            sections=sections,
            overall_guardrail_passed=overall_ok,
            overrides_applied=overrides or {},
            allowed_numbers=allowed_numbers,
            grounded_context=ctx,
        ).model_dump()

        self._append_audit(
            {
                "action": "generate_report",
                "track": canon_track,
                "mode": mode,
                "overrides_applied": overrides or {},
                "overall_guardrail_passed": overall_ok,
                "sections_count": len(SECTION_ORDER),
            }
        )
        return report

    def _rewrite_section_with_llm(
        self,
        section_id: str,
        current_text: str,
        action: str,
        user_note: str | None,
        allowed_numbers: list[float],
        context_summary: str,
        rejected_numbers: list[dict[str, Any]] | None = None,
    ) -> str:
        """Call the modern rewrite protocol or adapt a legacy callable client."""
        client = self.llm_client
        if client is None:
            raise RuntimeError("No LLM client is configured.")

        rewrite = getattr(client, "rewrite_section", None)
        if callable(rewrite):
            kwargs: dict[str, Any] = {
                "section_title": SECTION_TITLES_AR[section_id],
                "current_text": current_text,
                "action": action,
                "user_note": user_note,
                "allowed_numbers": allowed_numbers,
                "context_summary": context_summary,
            }
            if rejected_numbers is not None:
                kwargs["rejected_numbers"] = rejected_numbers
            return str(rewrite(**kwargs))

        payload = {
            "section_title": SECTION_TITLES_AR[section_id],
            "current_text": current_text,
            "action": action,
            "user_note": user_note,
            "allowed_numbers": allowed_numbers,
            "context_summary": context_summary,
            "rejected_numbers": rejected_numbers or [],
        }
        if callable(client):
            return str(client(section_id, payload))
        if hasattr(client, "generate"):
            return str(client.generate(section_id=section_id, **payload))
        raise TypeError("llm_client must define rewrite_section, generate, or be callable.")

    def edit_section(
        self,
        report_state: dict[str, Any],
        section_id: str,
        action: str,
        user_note: str | None = None,
    ) -> dict[str, Any]:
        """Edit a single section (`shorten`, `deepen`, `custom_note`) without touching other blocks."""
        if section_id not in SECTION_ORDER:
            raise ValueError(
                f"Invalid section_id '{section_id}'. Valid sections: {', '.join(SECTION_ORDER)}"
            )
        norm_action = action.strip().lower()
        if norm_action not in VALID_EDIT_ACTIONS:
            raise ValueError(
                f"Invalid edit action '{action}'. Valid actions: {', '.join(sorted(VALID_EDIT_ACTIONS))}"
            )
        if norm_action == "custom_note" and (not user_note or not user_note.strip()):
            raise ValueError("user_note is required when action='custom_note'.")

        updated_state = copy.deepcopy(report_state)
        sections = updated_state.get("sections", {})
        if section_id not in sections:
            raise ValueError(f"Section '{section_id}' missing from report_state.")

        before_content = str(sections[section_id].get("content", ""))
        before_hash = _sha256_text(before_content)

        ctx = updated_state.get("grounded_context")
        allowed_numbers = updated_state.get("allowed_numbers")
        if not ctx or not allowed_numbers:
            ctx, allowed_numbers = self._build_grounded_context(
                _normalize_track(updated_state.get("track", "both")),
                overrides=updated_state.get("overrides_applied"),
            )
            updated_state["grounded_context"] = ctx
            updated_state["allowed_numbers"] = allowed_numbers

        style = norm_action if norm_action in ("shorten", "deepen") else "standard"
        context_summary = json.dumps(ctx, ensure_ascii=False, sort_keys=True)
        llm_provider = (
            str(getattr(self.llm_client, "provider", "custom"))
            if self.llm_client is not None
            else "deterministic"
        )
        llm_model = getattr(self.llm_client, "model", None)
        guardrail_retries = 0
        generation_mode = "deterministic_fallback"
        fallback_reason: str | None = None
        new_draft: str | None = None

        if self.llm_client is not None:
            try:
                candidate = self._rewrite_section_with_llm(
                    section_id=section_id,
                    current_text=before_content,
                    action=norm_action,
                    user_note=user_note,
                    allowed_numbers=allowed_numbers,
                    context_summary=context_summary,
                )
                candidate_guardrail = verify_report_numbers(
                    generated_text=candidate,
                    allowed_numbers=allowed_numbers,
                    tolerance=self.tolerance,
                )
                if candidate_guardrail["hallucination_flag"]:
                    rejected_numbers = candidate_guardrail["ungrounded_numbers"]
                    guardrail_retries = 1
                    self._append_audit(
                        {
                            "action": "llm_guardrail_retry",
                            "section_id": section_id,
                            "edit_action": norm_action,
                            "generation_mode": "llm",
                            "llm_provider": llm_provider,
                            "llm_model": llm_model,
                            "guardrail_retries": guardrail_retries,
                            "rejected_numbers": rejected_numbers,
                        }
                    )
                    candidate = self._rewrite_section_with_llm(
                        section_id=section_id,
                        current_text=before_content,
                        action=norm_action,
                        user_note=user_note,
                        allowed_numbers=allowed_numbers,
                        context_summary=context_summary,
                        rejected_numbers=rejected_numbers,
                    )
                    candidate_guardrail = verify_report_numbers(
                        generated_text=candidate,
                        allowed_numbers=allowed_numbers,
                        tolerance=self.tolerance,
                    )

                if candidate_guardrail["passed"]:
                    new_draft = candidate
                    generation_mode = "llm"
                else:
                    fallback_reason = "guardrail_retry_failed"
            except Exception as exc:  # noqa: BLE001 - any provider failure must use the safe fallback
                fallback_reason = type(exc).__name__

        if generation_mode != "llm":
            new_draft = self._render_template_section(
                section_id=section_id,
                ctx=ctx,
                style=style,
                user_note=user_note,
            )

        if new_draft is None:
            raise RuntimeError("No draft was produced by the LLM or deterministic fallback.")

        new_block = self._build_verified_block(
            section_id=section_id,
            draft_text=new_draft,
            allowed_numbers=allowed_numbers,
            edit_action=norm_action,
            user_note=user_note,
            generation_mode=generation_mode,
            llm_provider=llm_provider,
            llm_model=llm_model,
            guardrail_retries=guardrail_retries,
        ).model_dump()

        after_hash = _sha256_text(new_block["content"])
        updated_state["sections"][section_id] = new_block
        updated_state["overall_guardrail_passed"] = all(
            not blk.get("hallucination_flag", False)
            for blk in updated_state["sections"].values()
        )

        audit_entry = self._append_audit(
            {
                "action": "edit_section",
                "section_id": section_id,
                "edit_action": norm_action,
                "user_note": user_note,
                "before_hash": before_hash,
                "after_hash": after_hash,
                "hallucination_flag": new_block["hallucination_flag"],
                "generation_mode": generation_mode,
                "llm_provider": llm_provider,
                "llm_model": llm_model,
                "guardrail_retries": guardrail_retries,
                "fallback_reason": fallback_reason,
            }
        )

        return {
            "section_id": section_id,
            "updated_section": new_block,
            "guardrail": new_block["guardrail"],
            "audit_entry": audit_entry,
            "generation_mode": generation_mode,
            "llm_provider": llm_provider,
            "llm_model": llm_model,
            "guardrail_retries": guardrail_retries,
            "fallback_reason": fallback_reason,
            "report_state": updated_state,
        }


_default_synthesizer = ReportSynthesizer()


def generate_report(
    track: str = "both",
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate a 7-block official policy report using the default synthesizer."""
    return _default_synthesizer.generate_report(track=track, overrides=overrides)


def edit_section(
    report_state: dict[str, Any],
    section_id: str,
    action: str,
    user_note: str | None = None,
) -> dict[str, Any]:
    """Partially edit one section of `report_state` using the default synthesizer."""
    return _default_synthesizer.edit_section(
        report_state=report_state,
        section_id=section_id,
        action=action,
        user_note=user_note,
    )
