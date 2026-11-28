# سجل التقدم والتسليم (`PROGRESS.md`)

## الحالة العامة

- **المرحلة الحالية المكتملة:** المرحلة 1 — النواة الحسابية، أداة التحقق الحتمي، تغليف FastAPI، وحزمة التوثيق المعيارية.
- **حالة الاختبارات الآلية:** `python -m pytest -v` ← **8 passed** (في `tests/test_engine.py`).
- **نطاق الـ MVP النشط:** مساران رأسيان (`oil_path` و`rate_path`).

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
  - تغليف المحرك عبر `api/main.py` (`GET /assumptions`, `POST /scenarios/oil`, `POST /scenarios/rates`, `POST /guardrail/verify-text`).
  - كتابة وتشغيل اختبارات `tests/test_engine.py` (8 اختبارات ناجحة).
  - إنشاء حزمة التوثيق الموحدة (`README.md`, `AGENTS.md`, `PROGRESS.md`, `docs/DECISIONS_LOG.md`, `docs/CODING_STANDARDS.md`, `docs/API_AND_DATA_CONTRACT.md`, `.gitignore`).
- [ ] **المرحلة 2: Hybrid RAG والمقارنة الزمنية لتقريري IMF** *(الخطوة القادمة)*
  - فهرسة المستندات واسترجاع الفقرات/الجداول مع فلاتر السنة والإصدار (`IMF 24/98` مقابل `IMF 26/69`).
  - تطبيق اختبارات المقارنة الزمنية (`GS-003`, `GS-004`) وبروتوكول كشف الأخطاء الصامتة للجداول العربية.
- [ ] **المرحلة 3: الواجهة التفاعلية، المحرر الجزئي، وتقييم Golden Set** *(مخطط لها)*
  - واجهة تفاعلية لتعديل الافتراضات (`overrides`) وعرض المسارات والأرقام بوسوم المصدر.
  - استكمال الأسئلة الـ 20 في `eval/golden_set_schema.json` وتشغيل التقييم الشامل.

---

## Next Session Handoff (نقطة التسليم للجلسة القادمة)

### 1. الملفات الجاهزة والمختبرة الآن
- `engine/fiscal_engine.py` — المحرك الحتمي الكامل لمساري النفط والفائدة مع سجل المراجعة `audit_log.jsonl`.
- `engine/guardrail.py` — التحقق من تكامل الجداول (`Cross-footing` + `FX/RTL`) والتحقق من أرقام النصوص المولَّدة.
- `api/main.py` — خادم FastAPI جاهز للتشغيل عبر `uvicorn api.main:app --reload`.
- `tests/test_engine.py` — 8 اختبارات تغطي `GS-001`, `GS-002`, `GS-005`, `verify_report_numbers`, `overrides`, `run_all_scenarios`, وواجهات FastAPI.

### 2. البيانات التي ما زالت `PROXY` أو `FALLBACK_ASSUMPTION` أو `NEEDS_INPUT` في `config/fiscal_assumptions.json`
- `interest_payments_budget`: `value = null`, `status = NEEDS_INPUT` (يُستخدم بديلاً عنه `interest_payments_proxy = 2298.0` بحالة `PROXY` من موازنة 25/26 لحين توفر البيان المالي 26/27).
- `variable_rate_debt_share`: `value = null`, `status = FALLBACK_ASSUMPTION`, `fallback_value = 0.5` (لحين توفر هيكل الدين المتغير/الثابت).
- `budget_reference_rate`: `value = 4.0`, `status = NEEDS_INPUT` (قيمة افتراضية مؤقتة).
- معاملات `elasticities` الموسومة `PLACEHOLDER` أو `USER_PROVIDED_UNVERIFIED` (`oil_subsidy_per_usd = 4.0`, `oil_pass_through_to_deficit = 1.0`, `oil_revenue_offset_per_usd = 0.3`, `rate_pass_through_variable = 0.6`, `rate_pass_through_rollover = 0.25`, `domestic_rate_beta_to_global = 0.5`).
- `scenarios` (`upside`, `baseline`, `downside`): قيم استرشادية موسومة `PLACEHOLDER` في `scenario_references`.

### 3. المهمة التالية مباشرة
البدء في **المرحلة 2**: بناء وحدة الاسترجاع الهجين (Hybrid RAG) والمقارنة الزمنية لربط تقارير صندوق النقد الدولي (`IMF 24/98` و`IMF 26/69`) وتقارير وزارة المالية، مع تمرير كل جدول مستخرج على `verify_table_integrity` وتمرير كل مخرج نصي على `verify_report_numbers`.
