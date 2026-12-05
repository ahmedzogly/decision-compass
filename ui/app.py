"""Arabic Streamlit dashboard for the Decision Compass FastAPI service."""

from __future__ import annotations

import html
import os
from pathlib import Path
from typing import Any

import httpx
import plotly.graph_objects as go
import streamlit as st

API_BASE_URL = os.getenv("DECISION_COMPASS_API_URL", "http://127.0.0.1:8000").rstrip("/")
REPORT_A = "IMF Country Report 24/98 (2024-04)"
REPORT_B = "IMF Country Report 26/69 (2026-02)"
TARGET_YEAR = "2026/27"
SCENARIO_KEYS = ("upside", "baseline", "downside")
SECTION_TAGS = {
    "[مستخرج من مصدر رسمي]": "official",
    "[محسوب برمجياً - Python]": "computed",
    "[افتراض قابل للتعديل]": "assumption",
}

st.set_page_config(
    page_title="بوصلة القرار | لوحة السياسات المالية",
    page_icon="🧭",
    layout="wide",
    initial_sidebar_state="expanded",
)

RTL_CSS = """
<style>
html, body, [class*="css"], .stApp { direction: rtl; text-align: right; }
[data-testid="stSidebar"] { direction: rtl; text-align: right; }
[data-testid="stTabs"] [role="tablist"] { direction: rtl; }
[data-testid="stMetric"] { direction: rtl; text-align: right; }
.dc-card { direction: rtl; text-align: right; line-height: 2; padding: .25rem 0; }
.dc-badge { display: inline-block; border-radius: 999px; padding: .1rem .65rem;
            margin: .1rem .2rem; font-size: .82rem; font-weight: 700; }
.dc-badge.official { color: #155eef; background: #eff6ff; border: 1px solid #bfdbfe; }
.dc-badge.computed { color: #137333; background: #ecfdf3; border: 1px solid #abefc6; }
.dc-badge.assumption { color: #b54708; background: #fffaeb; border: 1px solid #fedf89; }
.dc-badge.guardrail-ok { color: #067647; background: #ecfdf3; border: 1px solid #abefc6; }
.dc-badge.guardrail-failed { color: #b42318; background: #fef3f2; border: 1px solid #fecdca; }
.dc-muted { color: #667085; font-size: .9rem; }
st.json, pre, code { direction: ltr !important; text-align: left !important; }
</style>
"""


class BackendError(RuntimeError):
    """Readable error raised when the FastAPI service cannot fulfill a request."""


def api_request(
    method: str,
    path: str,
    *,
    base_url: str = API_BASE_URL,
    timeout: float | None = None,
    **kwargs: Any,
) -> Any:
    """Call the local FastAPI backend and normalize connection/HTTP errors."""
    try:
        response = httpx.request(
            method,
            f"{base_url.rstrip('/')}{path}",
            timeout=httpx.Timeout(timeout or 3.0, connect=1.0),
            trust_env=False,
            **kwargs,
        )
    except httpx.TimeoutException as exc:
        raise BackendError(
            "انتهت مهلة انتظار نموذج الذكاء الاصطناعي، يرجى المحاولة مرة أخرى."
        ) from exc
    except httpx.ConnectError as exc:
        raise BackendError(
            f"تعذر الاتصال بخادم FastAPI على {base_url}. تحقق من تشغيل الخادم ثم أعد المحاولة."
        ) from exc
    except httpx.RequestError as exc:
        raise BackendError(
            f"تعذر الاتصال بخادم FastAPI على {base_url}. تحقق من تشغيل الخادم ثم أعد المحاولة."
        ) from exc

    if response.is_error:
        try:
            payload = response.json()
            detail = payload.get("detail", payload)
        except ValueError:
            detail = response.text
        raise BackendError(f"ردّ الخادم بالحالة {response.status_code}: {detail}")

    try:
        return response.json()
    except ValueError as exc:
        raise BackendError("أعاد خادم FastAPI استجابة غير صالحة بصيغة JSON.") from exc


@st.cache_data(ttl=30, show_spinner=False)
def load_assumptions(base_url: str) -> dict[str, Any]:
    return api_request("GET", "/assumptions", base_url=base_url)


@st.cache_data(ttl=10, show_spinner=False)
def load_llm_status(base_url: str) -> dict[str, Any]:
    return api_request("GET", "/llm/status", base_url=base_url)


@st.cache_data(ttl=300, show_spinner=False)
def load_temporal_comparison(base_url: str, indicator: str) -> dict[str, Any]:
    return api_request(
        "POST",
        "/compare/temporal",
        base_url=base_url,
        json={
            "issuer": "IMF",
            "indicator": indicator,
            "target_year": TARGET_YEAR,
            "report_a": REPORT_A,
            "report_b": REPORT_B,
        },
    )


@st.cache_data(ttl=60, show_spinner=False)
def load_causal_trace(base_url: str, node: str) -> dict[str, Any]:
    return api_request(
        "GET",
        "/causal/trace",
        base_url=base_url,
        params={"node": node, "max_depth": 4},
    )


@st.cache_data(ttl=30, show_spinner=False)
def load_gs005(base_url: str) -> dict[str, Any]:
    return api_request("GET", "/guardrail/gs-005", base_url=base_url)


@st.cache_data(ttl=5, show_spinner=False)
def load_audit_logs(base_url: str, refresh_token: int) -> dict[str, Any]:
    return api_request("GET", "/audit/logs", base_url=base_url, params={"limit": 20})


def parameter_value(
    registry: dict[str, Any], section: str, key: str, fallback: float
) -> float:
    entry = registry.get(section, {}).get(key, {})
    value = entry.get("value")
    if value is None:
        value = entry.get("fallback_value", fallback)
    return float(value)


def format_number(value: Any, digits: int = 2) -> str:
    try:
        return f"{float(value):,.{digits}f}"
    except (TypeError, ValueError):
        return "غير متاح"


def format_page(value: Any) -> str:
    return str(value) if value is not None else "غير متاح"


def render_provenance_text(content: str) -> None:
    escaped = html.escape(content)
    for tag, kind in SECTION_TAGS.items():
        escaped = escaped.replace(tag, f'<span class="dc-badge {kind}">{tag}</span>')
    st.markdown(f'<div class="dc-card">{escaped}</div>', unsafe_allow_html=True)


def render_causal_flow(trace: dict[str, Any], title: str) -> None:
    edges = trace.get("edges_traversed", [])
    st.markdown(f"**{title}**")
    if not edges:
        affected = trace.get("affected_nodes", [])
        if affected:
            st.dataframe(
                [
                    {
                        "العقدة": row.get("node"),
                        "العمق": row.get("depth"),
                        "العلاقة": row.get("relation"),
                    }
                    for row in affected
                ],
                hide_index=True,
                use_container_width=True,
            )
        else:
            st.info("لا توجد عقد سببية مطابقة لهذا المسار.")
        return

    node_names: list[str] = []
    source_indexes: list[int] = []
    target_indexes: list[int] = []
    link_labels: list[str] = []
    for edge in edges:
        source = str(edge.get("source_node", ""))
        target = str(edge.get("target_node", ""))
        if not source or not target:
            continue
        if source not in node_names:
            node_names.append(source)
        if target not in node_names:
            node_names.append(target)
        source_indexes.append(node_names.index(source))
        target_indexes.append(node_names.index(target))
        link_labels.append(str(edge.get("relation", "")))

    if not source_indexes:
        st.info("لم تتوفر تفاصيل قابلة للرسم للمسار السببي.")
        return

    fig = go.Figure(
        go.Sankey(
            arrangement="snap",
            node={
                "label": node_names,
                "pad": 22,
                "thickness": 18,
                "line": {"color": "rgba(0,0,0,0)", "width": 0},
            },
            link={
                "source": source_indexes,
                "target": target_indexes,
                "value": [1] * len(source_indexes),
                "label": link_labels,
                "color": "rgba(160, 174, 192, 0.25)",
                "hovertemplate": "%{source.label} → %{target.label}<br>%{label}<extra></extra>",
            },
            textfont={"size": 13, "color": "#FFFFFF"},
        )
    )
    fig.update_layout(height=420, margin={"l": 10, "r": 10, "t": 15, "b": 15})
    st.plotly_chart(fig, use_container_width=True, key=f"causal-{title}")


@st.cache_data(ttl=5, show_spinner=False)
def simulate_scenario(
    base_url: str,
    track: str,
    value: float,
    overrides: dict[str, float],
) -> dict[str, Any]:
    endpoint = "/scenarios/oil" if track == "oil" else "/scenarios/rates"
    value_key = "brent_usd" if track == "oil" else "global_rate_pct"
    return api_request(
        "POST",
        endpoint,
        base_url=base_url,
        json={value_key: value, "overrides": overrides},
    )


@st.cache_data(ttl=5, show_spinner=False)
def scenario_results(
    base_url: str,
    track: str,
    scenarios: dict[str, Any],
    overrides: dict[str, float],
) -> dict[str, dict[str, Any]]:
    value_key = "brent_usd" if track == "oil" else "global_rate_pct"
    return {
        scenario_key: simulate_scenario(
            base_url,
            track,
            float(scenarios[scenario_key][value_key]),
            overrides,
        )
        for scenario_key in SCENARIO_KEYS
    }


def render_comparison_card(
    indicator_name: str, result: dict[str, Any], *, show_gap: bool = True
) -> dict[str, Any]:
    st.markdown(f"**{indicator_name} — {result.get('target_year', TARGET_YEAR)}**")
    col_a, col_b, col_gap = st.columns(3)
    col_a.metric("تقرير 2024", format_number(result.get("estimate_a"), 2))
    col_b.metric("تقرير 2026", format_number(result.get("estimate_b"), 2))
    if show_gap:
        col_gap.metric(
            "الفجوة المحسوبة (نقطة مئوية)",
            format_number(result.get("gap"), 2),
        )

    citation_rows = []
    for key, report_title in (("citation_a", "IMF 24/98"), ("citation_b", "IMF 26/69")):
        citation = result.get(key, {})
        citation_rows.append(
            {
                "التقرير": report_title,
                "القيمة": format_number(citation.get("value"), 2),
                "صفحة PDF": format_page(citation.get("pdf_page")),
                "الصفحة المطبوعة": format_page(citation.get("printed_page")),
                "المصدر": citation.get("provenance_tag", ""),
            }
        )
    st.dataframe(citation_rows, hide_index=True, use_container_width=True)
    st.caption(f"وسم الفرق: {result.get('computed_provenance_tag', '—')}")
    return result


def update_report_section(section_id: str, action: str, user_note: str | None = None) -> None:
    report_state = st.session_state.get("report_state")
    if not report_state:
        st.error("ولّد التقرير أولاً قبل تحرير أي كتلة.")
        return
    with st.spinner("جارٍ إعادة الصياغة عبر النموذج اللغوي وفحص الهلوسة..."):
        try:
            response = api_request(
                "POST",
                "/reports/edit-section",
                timeout=65.0,
                json={
                    "report_state": report_state,
                    "section_id": section_id,
                    "action": action,
                    "user_note": user_note,
                },
            )
        except BackendError as exc:
            st.error(str(exc))
            return

    updated_state = dict(report_state)
    updated_sections = dict(updated_state.get("sections", {}))
    updated_sections[section_id] = response["updated_section"]
    updated_state["sections"] = updated_sections
    updated_state["overall_guardrail_passed"] = all(
        not block.get("hallucination_flag", False) for block in updated_sections.values()
    )
    st.session_state.report_state = updated_state
    st.session_state.last_edit_audit = response.get("audit_entry", {})
    st.rerun()


def render_report_editor(overrides: dict[str, float]) -> None:
    try:
        llm_status = load_llm_status(API_BASE_URL)
    except BackendError:
        llm_status = {"provider": "deterministic", "model": None, "status": "deterministic_only"}

    provider_names = {
        "sovereigneg": "SovereignEG",
        "ollama": "Ollama",
        "openrouter": "OpenRouter",
        "deterministic": "محلي",
    }
    provider_key = str(llm_status.get("provider") or "deterministic")
    provider_label = provider_names.get(provider_key, provider_key)
    if llm_status.get("status") == "active":
        st.success(f"{provider_label} LLM + حارس الهلوسة ✓")
        if llm_status.get("model"):
            st.caption(f"النموذج النشط: {llm_status['model']}")
    else:
        st.info("الوضع الحتمي المحلي — لا يُرسل أي طلب إلى مزوّد خارجي.")

    if st.button("توليد التقرير الرسمي", type="primary", key="generate-report"):
        try:
            st.session_state.report_state = api_request(
                "POST",
                "/reports/generate",
                json={"track": "both", "overrides": overrides},
            )
            st.session_state.last_edit_audit = None
        except BackendError as exc:
            st.error(str(exc))

    report = st.session_state.get("report_state")
    if not report:
        st.info("اضغط «توليد التقرير الرسمي» لإنشاء الكتل السبع بالافتراضات الحالية.")
        return

    st.caption(
        f"وضع التوليد: {report.get('mode', 'deterministic_template')} · "
        f"تاريخ الإنشاء: {report.get('generated_at', 'غير متاح')}"
    )
    if report.get("overall_guardrail_passed"):
        st.success("اجتازت جميع كتل التقرير فحص الأرقام.")
    else:
        st.warning("توجد كتلة محجوبة أو لم تجتز فحص Guardrail.")

    for section_id in report.get("section_order", []):
        block = report.get("sections", {}).get(section_id)
        if not block:
            continue
        with st.container(border=True):
            title_col, status_col = st.columns([5, 1])
            title_col.subheader(block.get("title_ar", section_id))
            if block.get("hallucination_flag") or block.get("blocked"):
                status_col.markdown(
                    '<span class="dc-badge guardrail-failed">محجوب — راجع الأرقام</span>',
                    unsafe_allow_html=True,
                )
            else:
                status_col.markdown(
                    '<span class="dc-badge guardrail-ok">صفر هلوسة ✓</span>',
                    unsafe_allow_html=True,
                )

            render_provenance_text(str(block.get("content", "")))
            generation_mode = block.get("generation_mode")
            block_provider = str(block.get("llm_provider") or "deterministic")
            block_provider_label = provider_names.get(block_provider, block_provider)
            if generation_mode == "llm":
                st.caption(
                    f"تم تحرير هذه الفقرة عبر {block_provider_label} LLM؛ "
                    f"إعادات Guardrail: {block.get('guardrail_retries', 0)}."
                )
            elif generation_mode == "deterministic_fallback":
                st.caption(
                    f"تم تحرير هذه الفقرة بالوضع الحتمي (Fallback)؛ "
                    f"المزوّد: {block_provider_label}؛ "
                    f"إعادات Guardrail: {block.get('guardrail_retries', 0)}."
                )
            guardrail = block.get("guardrail", {})
            with st.expander("تفاصيل فحص Guardrail", expanded=False):
                st.json(guardrail)

            short_col, deepen_col = st.columns(2)
            if short_col.button("اختصار للعرض الوزاري", key=f"shorten-{section_id}"):
                update_report_section(section_id, "shorten")
            if deepen_col.button("تعميق التحليل", key=f"deepen-{section_id}"):
                update_report_section(section_id, "deepen")

            note_col, edit_col = st.columns([4, 1])
            note = note_col.text_input(
                "توجيه بشري مخصص",
                key=f"custom-note-{section_id}",
                label_visibility="collapsed",
                placeholder="اكتب توجيهاً لتحرير هذه الفقرة فقط",
            )
            if edit_col.button("إعادة توليد الفقرة", key=f"custom-{section_id}"):
                if not note.strip():
                    st.warning("أدخل توجيهاً بشرياً قبل إعادة التوليد.")
                else:
                    update_report_section(section_id, "custom_note", note)

    audit_entry = st.session_state.get("last_edit_audit")
    if audit_entry:
        st.caption(
            "آخر تعديل مسجل — "
            f"{audit_entry.get('section_id', '—')} / {audit_entry.get('edit_action', '—')} · "
            f"{audit_entry.get('timestamp', '—')}"
        )


def run_dashboard() -> None:
    st.markdown(RTL_CSS, unsafe_allow_html=True)
    st.title("🧭 بوصلة القرار")
    st.caption("لوحة تحليل السياسات المالية — نتائج حتمية من محرك Python عبر FastAPI")

    try:
        assumptions = load_assumptions(API_BASE_URL)
    except BackendError as exc:
        st.error(str(exc))
        st.info(
            "شغّل الخادم أولاً في نافذة طرفية: "
            "`uvicorn api.main:app --reload`، ثم أعد تحميل هذه الصفحة."
        )
        return

    scenarios = assumptions.get("scenarios", {})
    baseline = scenarios.get("baseline", {})

    with st.sidebar:
        st.header("مدخلات المحاكاة")
        st.caption("التغييرات تمر كـ overrides للذاكرة ولا تعدّل ملفات الافتراضات.")
        brent_price = st.slider(
            "سعر برنت (دولار/برميل)",
            min_value=50.0,
            max_value=130.0,
            value=float(baseline.get("brent_usd", 85.0)),
            step=1.0,
        )
        global_rate = st.slider(
            "الفائدة العالمية SOFR/Fed (%)",
            min_value=2.0,
            max_value=8.0,
            value=float(baseline.get("global_rate_pct", 4.0)),
            step=0.25,
        )
        pass_through_ratio = st.slider(
            "نسبة التمرير للمستهلك",
            min_value=0.0,
            max_value=1.0,
            value=parameter_value(assumptions, "elasticities", "pass_through_ratio", 0.0),
            step=0.05,
        )
        oil_sensitivity = st.slider(
            "حساسية دعم النفط (مليار جنيه/دولار)",
            min_value=0.0,
            max_value=10.0,
            value=parameter_value(assumptions, "elasticities", "oil_subsidy_per_usd", 4.0),
            step=0.25,
        )
        domestic_beta = st.slider(
            "انتقال الفائدة إلى السوق المحلي",
            min_value=0.0,
            max_value=2.0,
            value=parameter_value(
                assumptions, "elasticities", "domestic_rate_beta_to_global", 0.5
            ),
            step=0.05,
        )

    overrides = {
        "pass_through_ratio": pass_through_ratio,
        "oil_subsidy_per_usd": oil_sensitivity,
        "domestic_rate_beta_to_global": domestic_beta,
    }
    tab_scenarios, tab_temporal, tab_report, tab_governance, tab_ingestion = st.tabs(
        [
            "١. السيناريوهات",
            "٢. المقارنة الزمنية",
            "٣. التقرير والمحرر",
            "٤. الحوكمة",
            "٥. استيعاب واعتماد البيانات",
        ]
    )

    with tab_scenarios:
        st.header("محاكاة السيناريوهات والإنذار المبكر")
        try:
            current_oil = simulate_scenario(API_BASE_URL, "oil", brent_price, overrides)
            current_rate = simulate_scenario(API_BASE_URL, "rates", global_rate, overrides)
        except BackendError as exc:
            st.error(str(exc))
        else:
            kpi_row_1 = st.columns(2)
            kpi_row_2 = st.columns(2)
            kpi_row_1[0].metric(
                "التغير في العجز الكلي",
                f"{format_number(current_oil.get('delta_deficit'))} مليار ج.م",
                help="ناتج محرك FiscalEngine لمسار النفط.",
            )
            kpi_row_1[1].metric(
                "العجز كنسبة من الناتج",
                f"{format_number(current_oil.get('deficit_pct_gdp'), 2)}%",
            )
            kpi_row_2[0].metric(
                "تغير الفوائد: محلي + خارجي",
                f"{format_number(current_rate.get('delta_domestic'))} + "
                f"{format_number(current_rate.get('delta_external'))} مليار ج.م",
                delta=f"الإجمالي من المحرك: {format_number(current_rate.get('delta_interest'))} مليار ج.م",
                delta_color="off",
            )
            kpi_row_2[1].metric(
                "الفوائد إلى الإيرادات (نسبة مئوية)",
                f"{format_number(current_rate.get('interest_to_revenue') * 100, 1)}%",
            )

            st.caption(
                f"المخرجات موسومة: {current_oil.get('provenance_tag', '')} · "
                f"{current_rate.get('provenance_tag', '')}"
            )

        if all(key in scenarios for key in SCENARIO_KEYS):
            chart_col_oil, chart_col_rates = st.columns(2)
            try:
                oil_results = scenario_results(API_BASE_URL, "oil", scenarios, overrides)
                rate_results = scenario_results(API_BASE_URL, "rates", scenarios, overrides)
            except BackendError as exc:
                st.error(f"تعذر تحميل مقارنة السيناريوهات: {exc}")
            else:
                labels = [scenarios[key].get("label_ar", key) for key in SCENARIO_KEYS]
                with chart_col_oil:
                    st.subheader("أثر السيناريوهات على العجز")
                    oil_fig = go.Figure(
                        go.Bar(
                            x=labels,
                            y=[oil_results[key]["delta_deficit"] for key in SCENARIO_KEYS],
                            marker_color=["#12b76a", "#2e90fa", "#f04438"],
                            text=[
                                format_number(oil_results[key]["delta_deficit"])
                                for key in SCENARIO_KEYS
                            ],
                            textposition="auto",
                            hovertemplate="%{x}<br>تغير العجز: %{y:,.2f} مليار ج.م<extra></extra>",
                        )
                    )
                    oil_fig.update_layout(
                        yaxis_title="مليار جنيه",
                        xaxis_title="السيناريو",
                        height=360,
                        margin={"l": 15, "r": 15, "t": 20, "b": 15},
                    )
                    st.plotly_chart(oil_fig, use_container_width=True, key="oil-scenario-chart")

                with chart_col_rates:
                    st.subheader("مسار الفوائد: محلي وخارجي")
                    rate_fig = go.Figure()
                    rate_fig.add_bar(
                        name="القناة المحلية",
                        x=labels,
                        y=[rate_results[key]["delta_domestic"] for key in SCENARIO_KEYS],
                    )
                    rate_fig.add_bar(
                        name="القناة الخارجية",
                        x=labels,
                        y=[rate_results[key]["delta_external"] for key in SCENARIO_KEYS],
                    )
                    rate_fig.add_scatter(
                        name="إجمالي التغير المحسوب",
                        x=labels,
                        y=[rate_results[key]["delta_interest"] for key in SCENARIO_KEYS],
                        mode="lines+markers",
                        yaxis="y2",
                    )
                    rate_fig.update_layout(
                        barmode="group",
                        yaxis_title="مليار جنيه (كل قناة)",
                        yaxis2={"title": "الإجمالي (مليار جنيه)", "overlaying": "y", "side": "right"},
                        height=360,
                        margin={"l": 15, "r": 15, "t": 20, "b": 15},
                    )
                    st.plotly_chart(rate_fig, use_container_width=True, key="rate-scenario-chart")

        st.divider()
        st.subheader("مسار تتبع السببية")
        causal_col_oil, causal_col_rates = st.columns(2)
        for column, node, title in (
            (causal_col_oil, "سعر برنت العالمي", "من سعر برنت إلى بنود الموازنة"),
            (causal_col_rates, "الفائدة العالمية (SOFR/Fed)", "من الفائدة العالمية إلى خدمة الدين"),
        ):
            with column:
                try:
                    trace = load_causal_trace(API_BASE_URL, node)
                    render_causal_flow(trace, title)
                except BackendError as exc:
                    st.warning(str(exc))

    with tab_temporal:
        st.header("المقارنة الزمنية: IMF 2024 مقابل IMF 2026")
        st.caption(f"السنة المستهدفة: {TARGET_YEAR} · المصدران: IMF 24/98 وIMF 26/69")
        indicators = (
            ("الفوائد كنسبة من الناتج", "interest_pct_gdp"),
            ("الرصيد الكلي / العجز", "overall_balance_pct_gdp"),
            ("دعم الوقود كنسبة من الناتج", "fuel_subsidy_pct_gdp"),
        )
        results_by_indicator: dict[str, dict[str, Any]] = {}
        for label, indicator in indicators:
            with st.container(border=True):
                try:
                    result = load_temporal_comparison(API_BASE_URL, indicator)
                    results_by_indicator[indicator] = result
                    render_comparison_card(label, result)
                except BackendError as exc:
                    st.error(f"{label}: {exc}")

        balance_result = results_by_indicator.get("overall_balance_pct_gdp")
        if balance_result:
            gap_alerts = balance_result.get("knowledge_gaps", [])
            if gap_alerts:
                gap = gap_alerts[0]
                st.warning(
                    "فجوة معرفية/تعريفية مكتشفة تلقائياً: تقدير IMF للرصيد الكلي "
                    f"{format_number(gap.get('external_estimate'))}% مقابل هدف الموازنة "
                    f"{format_number(gap.get('domestic_benchmark_value'))}% من الناتج؛ "
                    f"الفارق {format_number(gap.get('discrepancy_pp'))} نقطة مئوية. "
                    f"{gap.get('explanation_ar', '')}"
                )
                st.caption(f"وسم الفجوة: {gap.get('provenance_tag', '')}")
            else:
                st.info("لم تُرجع المقارنة فجوة معرفية لهذا المؤشر.")

        plot_results = [
            (label, results_by_indicator.get(indicator)) for label, indicator in indicators
        ]
        plot_results = [(label, result) for label, result in plot_results if result]
        if plot_results:
            temporal_fig = go.Figure()
            temporal_fig.add_bar(
                name="IMF 24/98 (2024)",
                x=[label for label, _ in plot_results],
                y=[result["estimate_a"] for _, result in plot_results],
            )
            temporal_fig.add_bar(
                name="IMF 26/69 (2026)",
                x=[label for label, _ in plot_results],
                y=[result["estimate_b"] for _, result in plot_results],
            )
            temporal_fig.update_layout(
                barmode="group",
                yaxis_title="نسبة من الناتج المحلي (%)",
                height=390,
                margin={"l": 15, "r": 15, "t": 20, "b": 15},
            )
            st.plotly_chart(temporal_fig, use_container_width=True, key="temporal-comparison-chart")

    with tab_report:
        st.header("التقرير الرسمي والمحرر الجزئي")
        render_report_editor(overrides)

    with tab_governance:
        st.header("الحوكمة وكشف الأخطاء الصامتة")
        st.subheader("GS-005 — فحص انعكاس ترتيب RTL")
        st.write(
            "يعرض الفحص مقارنة القراءة المعكوسة التي نسبتها طبقة النص إلى 2025 "
            "بالقراءة المؤكدة من مكونات الجدول، ويستدعي Guardrail على الخادم."
        )
        if st.button("تشغيل فحص GS-005", key="run-gs005"):
            try:
                st.session_state.gs005_result = load_gs005(API_BASE_URL)
            except BackendError as exc:
                st.error(str(exc))

        gs005 = st.session_state.get("gs005_result")
        if gs005:
            st.caption(
                f"المصدر: {gs005.get('source', {}).get('document')} · "
                f"PDF ص{gs005.get('source', {}).get('pdf_page')} / "
                f"مطبوع ص{gs005.get('source', {}).get('printed_page')} · "
                f"{gs005.get('source', {}).get('provenance_tag')}"
            )
            reversed_reading = gs005["readings"]["rtl_reversed"]
            verified_reading = gs005["readings"]["verified"]
            wrong_col, right_col = st.columns(2)
            with wrong_col, st.container(border=True):
                st.markdown("#### قراءة طبقة النص — مرفوضة")
                st.metric(
                    "إجمالي الدين الخارجي",
                    f"{format_number(reversed_reading['total_usd_m'], 0)} مليون دولار",
                )
                st.metric("النمو المنسوب", f"+{format_number(reversed_reading['growth_pct'], 1)}%")
                st.error(
                    "رفض Guardrail"
                    if not reversed_reading["guardrail"]["passed"]
                    else "اجتازت الفحص"
                )
                for message in reversed_reading["guardrail"].get("errors", []):
                    st.caption(f"• {message}")
            with right_col, st.container(border=True):
                st.markdown("#### القراءة الموثقة — مقبولة")
                st.metric(
                    "إجمالي الدين الخارجي",
                    f"{format_number(verified_reading['total_usd_m'], 0)} مليون دولار",
                )
                st.metric("النمو الموثق", f"{format_number(verified_reading['growth_pct'], 1)}%")
                st.success(
                    "اجتازت Guardrail"
                    if verified_reading["guardrail"]["passed"]
                    else "لم تجتز الفحص"
                )
                st.caption(
                    f"المطابقة الإجمالية: {verified_reading['guardrail'].get('cross_foot_ok')} · "
                    f"فحص FX/RTL: {verified_reading['guardrail'].get('fx_check_ok')}"
                )
        else:
            st.info("اضغط «تشغيل فحص GS-005» لعرض نتيجة التحقق الحتمية.")

        st.divider()
        st.subheader("سجل العمليات والتعديلات البشرية — آخر 20 عملية")
        refresh_token = int(st.session_state.get("audit_refresh_token", 0))
        if st.button("تحديث سجل الحوكمة", key="refresh-audit"):
            refresh_token += 1
            st.session_state.audit_refresh_token = refresh_token
        try:
            audit_response = load_audit_logs(API_BASE_URL, refresh_token)
            logs = audit_response.get("logs", [])
            st.caption(f"عدد العمليات المعروضة: {len(logs)}")
            chain_valid = bool(audit_response.get("chain_valid", False))
            head_hash = str(audit_response.get("head_hash", ""))
            chained_entries = int(audit_response.get("chained_entries", 0))
            if chain_valid:
                st.success("سلسلة التدقيق سليمة (tamper-evident)")
            else:
                st.error("تحذير: تعذر التحقق من سلسلة التدقيق أو اكتُشف كسر فيها")

            start_snapshot = st.session_state.get("audit_chain_start_snapshot")
            if start_snapshot is None:
                start_snapshot = {
                    "head_hash": head_hash,
                    "chained_entries": chained_entries,
                }
                st.session_state.audit_chain_start_snapshot = start_snapshot
            st.caption(
                "رأس السلسلة عند بداية العرض: "
                f"{start_snapshot['head_hash']} · "
                f"القيود حينها: {start_snapshot['chained_entries']} · "
                f"الرأس الحالي: {head_hash} · القيود الحالية: {chained_entries}"
            )
            if logs:
                st.dataframe(
                    [
                        {
                            "الوقت": row.get("timestamp"),
                            "العملية": row.get("action"),
                            "القسم": row.get("section_id"),
                            "إجراء التحرير": row.get("edit_action"),
                            "ملاحظة المستخدم": row.get("user_note"),
                            "قبل": row.get("before_hash"),
                            "بعد": row.get("after_hash"),
                            "هلوسة": row.get("hallucination_flag"),
                        }
                        for row in logs
                    ],
                    hide_index=True,
                    use_container_width=True,
                )
            else:
                st.info("لا توجد عمليات مسجلة بعد.")
        except BackendError as exc:
            st.error(str(exc))

    with tab_ingestion:
        st.header("استيعاب واعتماد البيانات")
        st.caption("البيانات المرفوعة تبقى في قائمة مراجعة معزولة حتى اعتمادها خادمياً.")

        def submit_ingestion_file(file_name: str, file_bytes: bytes, metadata: dict[str, str]) -> None:
            try:
                result = api_request(
                    "POST",
                    "/ingest/upload",
                    base_url=API_BASE_URL,
                    files={"file": (file_name, file_bytes)},
                    data=metadata,
                )
                st.session_state.ingestion_batch_id = result["batch_id"]
                st.success(f"تم استلام الحزمة {result['batch_id']} بالحالة {result['status']}.")
            except BackendError as exc:
                st.error(str(exc))

        with st.form("ingestion-upload-form"):
            uploaded_file = st.file_uploader("ملف CSV أو XLSX", type=["csv", "xlsx"])
            upload_col_a, upload_col_b = st.columns(2)
            with upload_col_a:
                vintage_id = st.text_input("vintage_id", value="NOV-2026-v1")
                accounting_basis = st.text_input("الأساس المحاسبي", value="cash")
            with upload_col_b:
                source_name = st.text_input("المصدر", value="")
                upload_actor = st.text_input("المراجع", value="")
            upload_submitted = st.form_submit_button("رفع وفحص الملف")

        if upload_submitted:
            if uploaded_file is None:
                st.warning("اختر ملفاً قبل الرفع.")
            elif not all((vintage_id.strip(), accounting_basis.strip(), source_name.strip(), upload_actor.strip())):
                st.warning("أكمل بيانات الإصدار والأساس والمصدر والمراجع.")
            else:
                submit_ingestion_file(
                    uploaded_file.name,
                    uploaded_file.getvalue(),
                    {
                        "vintage_id": vintage_id,
                        "accounting_basis": accounting_basis,
                        "source_name": source_name,
                        "actor": upload_actor,
                    },
                )

        quick_left, quick_right = st.columns(2)
        quick_metadata = {
            "vintage_id": "NOV-2026-demo",
            "accounting_basis": "cash",
            "source_name": "عينة تعليمية",
            "actor": "مراجع البيانات",
        }
        samples_dir = Path(__file__).resolve().parents[1] / "data" / "samples"
        with quick_left:
            if st.button("تجربة ملف سليم", key="ingestion-valid-sample"):
                sample = samples_dir / "valid_fiscal_nov2026.csv"
                submit_ingestion_file(sample.name, sample.read_bytes(), quick_metadata)
        with quick_right:
            if st.button("تجربة ملف به خطأ GS-005", key="ingestion-broken-sample"):
                sample = samples_dir / "broken_gs005_exception_demo.csv"
                submit_ingestion_file(sample.name, sample.read_bytes(), quick_metadata)

        try:
            batch_list = api_request("GET", "/ingest/batches", base_url=API_BASE_URL).get("batches", [])
            if batch_list:
                batch_ids = [item["batch_id"] for item in batch_list]
                saved_id = st.session_state.get("ingestion_batch_id")
                selected_index = batch_ids.index(saved_id) if saved_id in batch_ids else 0
                selected_id = st.selectbox(
                    "حزمة المراجعة",
                    batch_ids,
                    index=selected_index,
                    format_func=lambda value: next(
                        f"{item.get('filename')} · {item.get('status')} · {value[:8]}"
                        for item in batch_list
                        if item["batch_id"] == value
                    ),
                )
                st.session_state.ingestion_batch_id = selected_id
                batch = api_request("GET", f"/ingest/batches/{selected_id}", base_url=API_BASE_URL)
                status = batch.get("status")
                if status == "VERIFIED":
                    st.success("الحزمة اجتازت فحص الخادم — VERIFIED")
                elif status == "EXCEPTION_PENDING":
                    st.error("الحزمة بانتظار معالجة الاستثناءات — EXCEPTION_PENDING")
                elif status == "APPROVED":
                    st.info("تم اعتماد الحزمة — APPROVED")
                else:
                    st.caption("الحزمة مرفوضة — REJECTED")

                exceptions = batch.get("exceptions", [])
                if exceptions:
                    st.subheader("الاستثناءات")
                    st.dataframe(exceptions, hide_index=True, use_container_width=True)
                else:
                    st.caption("لا توجد استثناءات حظر.")
                cross_footing = batch.get("cross_footing", [])
                if cross_footing:
                    st.subheader("تفاصيل المطابقة والفوارق")
                    st.dataframe(cross_footing, hide_index=True, use_container_width=True)

                st.subheader("مراجعة الصفوف والقيم العشرية")
                editor_rows = st.data_editor(
                    batch.get("rows", []),
                    key=f"ingestion-editor-{selected_id}",
                    hide_index=True,
                    use_container_width=True,
                    disabled=["row_id", "metric_id", "label_ar", "ref_period", "row_type", "group_id", "unit", "footnote"],
                )
                if hasattr(editor_rows, "to_dict"):
                    editor_rows = editor_rows.to_dict(orient="records")
                rows_changed = editor_rows != batch.get("rows", [])
                action_actor = st.text_input(
                    "المراجع المنفذ للإجراء",
                    value="مراجع البيانات",
                    key="ingestion-action-actor",
                )
                reason = st.text_input(
                    "سبب الاعتماد/تجاوز الحاشية",
                    key=f"ingestion-reason-{selected_id}",
                )
                action_col_a, action_col_b = st.columns(2)
                with action_col_a:
                    if st.button("إعادة فحص التطابق", key=f"ingestion-reverify-{selected_id}"):
                        try:
                            updated = api_request(
                                "POST",
                                f"/ingest/batches/{selected_id}/resolve",
                                base_url=API_BASE_URL,
                                json={
                                    "action": "edit_and_reverify",
                                    "actor": action_actor,
                                    "reason": reason,
                                    "updated_rows": editor_rows,
                                },
                            )
                            st.session_state.ingestion_batch_id = updated["batch_id"]
                            st.rerun()
                        except BackendError as exc:
                            st.error(str(exc))

                blocking_exists = any(item.get("blocking", True) for item in exceptions)
                footnote_pending = any(item.get("code") == "FOOTNOTE_REVIEW" for item in exceptions)
                approval_allowed = (
                    status in {"VERIFIED", "EXCEPTION_PENDING"}
                    and not blocking_exists
                    and not rows_changed
                    and (not footnote_pending or bool(reason.strip()))
                )
                with action_col_b:
                    if st.button(
                        "اعتماد وإدخال السجلات",
                        key=f"ingestion-approve-{selected_id}",
                        disabled=not approval_allowed,
                    ):
                        try:
                            api_request(
                                "POST",
                                f"/ingest/batches/{selected_id}/resolve",
                                base_url=API_BASE_URL,
                                json={"action": "approve", "actor": action_actor, "reason": reason},
                            )
                            st.rerun()
                        except BackendError as exc:
                            st.error(str(exc))
                if rows_changed:
                    st.caption("احفظ التعديلات عبر «إعادة فحص التطابق» قبل الاعتماد.")
                elif blocking_exists:
                    st.caption("الاعتماد معطل لوجود استثناء حظر؛ لا يمكن تجاوزه بشرياً.")
                elif footnote_pending and not reason.strip():
                    st.caption("يلزم سبب غير فارغ لتجاوز مراجعة الحاشية.")
            else:
                st.info("لا توجد حزم مرفوعة بعد. ارفع ملفاً أو جرّب إحدى العينتين.")

            approved_records = api_request("GET", "/ingest/approved", base_url=API_BASE_URL).get("records", [])
            st.subheader("السجلات المعتمدة")
            identity_fields = ["metric_id", "ref_period", "vintage_id", "status", "accounting_basis", "unit"]
            approved_columns = identity_fields + ["value", "batch_id", "approved_by", "approved_at"]
            st.dataframe(
                [{key: row.get(key) for key in approved_columns} for row in approved_records],
                hide_index=True,
                use_container_width=True,
            )
            st.info("كل اعتماد يُسجل في سلسلة التدقيق المعروضة في تبويب ٤. الحوكمة.")
        except BackendError as exc:
            st.error(str(exc))


run_dashboard()
