# سجل التقدم والتسليم (`PROGRESS.md`)

## الحالة العامة

- **المرحلة الحالية المكتملة:** المرحلة 2 — جدول العلاقات السببية، محرك الاسترجاع الهجين (Hybrid RAG)، ومحرك المقارنة الزمنية وكشف الفجوات المعرفية.
- **حالة الاختبارات الآلية:** `python -m pytest -v` ← **17 passed** (`8` في `tests/test_engine.py` + `9` في `tests/test_rag_and_temporal.py`).
- **نطاق الـ MVP النشط:** مساران رأسيان (`oil_path` و`rate_path`) مع تتبع سببي واسترجاع هجين ومقارنة زمنية موثقة.

---

## سجل المراحل (Roadmap Checklist)

- [x] **المرحلة 0: تجهيز البيانات والتوثيق**
  - جمع ملفات PDF وExcel المصدرية في `data/raw/`.
  - توثيق الأرقام المستخرجة في `data/extracted/source_extracts.json`.
  - إعداد `config/fiscal_assumptions.json` و`eval/golden_set_schema.json` ووثائق المنهجية والتقييم.
- [x] **المرحلة 1: النواة الحسابية، التحقق، وFastAPI**
  - توحيد التوثيق والإعدادات (معادلة `rate_path` ثنائية القناة، حالة `FALLBACK_ASSUMPTION` لـ `variable_rate_debt_share`، ومسار `GS-005`).
  - بناء `engine/fiscal_engine.py` (المسارين + `run_all_scenarios` + `overrides` + `audit_log.jsonl`).
  - بناء `engine/guardrail.py` (`verify_table_integrity` + `verify_report_numbers`).
  - تغليف المحرك عبر `api/main.py` وحزمة التوثيق الموحدة (`README.md`, `AGENTS.md`, `docs/`).
- [x] **المرحلة 2: جدول العلاقات السببية، الـ Hybrid RAG، والمقارنة الزمنية**
  - بناء جدول العلاقات السببية `config/causal_ontology.json` (18 علاقة موثقة تغطي مساري الطاقة والفائدة وفق `ADR-001`).
  - بناء محرك تتبع السببية `engine/causal_engine.py` (`trace_impact`) مع ربط العقد بمعاملات `fiscal_assumptions.json`.
  - بناء طبقة الاسترجاع الهجين المحلية `rag/hybrid_retriever.py` (Okapi BM25 + TF-IDF Character/Subword Cosine Similarity) مع فلاتر إلزامية (`issuer`, `doc_date`, `target_year`, `page`) وحفظ `pdf_page` و`printed_page` لمستخرجات `source_extracts.json` ومقتطفات تقريري IMF (`24/98` و`26/69`).
  - بناء محرك المقارنة الزمنية `engine/temporal_comparator.py` (`compare_estimates`) لحساب الفروق في Python وكشف الفجوات المعرفية تلقائياً (مثل عجز IMF `-7.0%` مقابل هدف الموازنة `-4.9%`).
  - إضافة نقاط FastAPI الجديدة (`GET /causal/trace`, `POST /rag/search`, `POST /compare/temporal`) وتحديث `docs/API_AND_DATA_CONTRACT.md`.
  - كتابة وتشغيل اختبارات `tests/test_rag_and_temporal.py` (اجتياز `GS-003` و`GS-004` وكشف الفجوة المعرفية وتتبع السببية والـ RAG).
- [ ] **المرحلة 3: الواجهة التفاعلية، المحرر الجزئي، وتقييم Golden Set** *(الخطوة القادمة)*
  - بناء الواجهة التفاعلية لتعديل الافتراضات (`overrides`) وعرض المسارات السببية والمقارنات الزمنية والأرقام بوسوم المصدر.
  - محرر التقارير الجزئي المحروس بـ `verify_report_numbers`.
  - استكمال باقي أسئلة `eval/golden_set_schema.json` وتشغيل التقييم الشامل.

---

## Next Session Handoff (نقطة التسليم للجلسة القادمة)

### 1. الملفات الجاهزة والمختبرة الآن
- `config/causal_ontology.json` و`engine/causal_engine.py` — تتبع الأثر السببي للمسارين وربط المعاملات البرمجية.
- `rag/hybrid_retriever.py` — استرجاع هجين محلي سريع بدون Docker مع تصفية Metadata صارمة وحفظ أرقام صفحات PDF والمطبوع.
- `engine/temporal_comparator.py` — مقارنة التقديرات الزمنية (`IMF 24/98` مقابل `IMF 26/69`) وكشف الفجوات المعرفية آلياً.
- `engine/fiscal_engine.py` و`engine/guardrail.py` — النواة الحسابية وفحص تكامل الجداول والنصوص.
- `api/main.py` — 7 نقاط نهاية جاهزة وموثقة في `docs/API_AND_DATA_CONTRACT.md`.
- `tests/test_engine.py` + `tests/test_rag_and_temporal.py` — **17 اختباراً آلياً ناجحاً** تغطي `GS-001` إلى `GS-005`، والسببية، والـ RAG، والـ API.

### 2. البيانات التي ما زالت `PROXY` أو `FALLBACK_ASSUMPTION` أو `NEEDS_INPUT` في `config/fiscal_assumptions.json`
- `interest_payments_budget`: `value = null`, `status = NEEDS_INPUT` (يُستخدم بديلاً عنه `interest_payments_proxy = 2298.0` بحالة `PROXY` من موازنة 25/26 لحين توفر البيان المالي 26/27).
- `variable_rate_debt_share`: `value = null`, `status = FALLBACK_ASSUMPTION`, `fallback_value = 0.5` (لحين توفر هيكل الدين المتغير/الثابت).
- `budget_reference_rate`: `value = 4.0`, `status = NEEDS_INPUT` (قيمة افتراضية مؤقتة).
- معاملات `elasticities` الموسومة `PLACEHOLDER` أو `USER_PROVIDED_UNVERIFIED` (`oil_subsidy_per_usd = 4.0`, `oil_pass_through_to_deficit = 1.0`, `oil_revenue_offset_per_usd = 0.3`, `rate_pass_through_variable = 0.6`, `rate_pass_through_rollover = 0.25`, `domestic_rate_beta_to_global = 0.5`).

### 3. المهمة التالية مباشرة
البدء في **المرحلة 3**: بناء الواجهة التفاعلية (Frontend / Dashboard) والمحرر الجزئي المدعوم بـ `guardrail` لربط جميع نقاط `api/main.py` السبع في تجربة مستخدم متكاملة لصانع القرار، واستكمال التقييم المرجعي على `Golden Set`.
