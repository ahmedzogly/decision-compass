# سجل التقدم والتسليم (`PROGRESS.md`)

## الحالة العامة

- **المرحلة الحالية المكتملة:** المرحلة 3A — مولّد التقرير السياساتي الهيكلي (7 كتل)، المحرر الجزئي للفقرات، وتكامل الـ Guardrail وسجل المراجعة.
- **حالة الاختبارات الآلية:** `py -3.13 -m pytest -v` ← **25 passed** (`8` في `tests/test_engine.py` + `9` في `tests/test_rag_and_temporal.py` + `8` في `tests/test_reports.py`؛ أُعيد التحقق بعد إصلاح اختصار الملخص التنفيذي).
- **نطاق الـ MVP النشط:** مساران رأسيان (`oil_to_budget` و`rates_to_debt_service`) مع تتبع سببي، استرجاع هجين، مقارنة زمنية، وتوليد/تحرير تقارير رسمية محروسة بـ Guardrail.

---

## سجل المراحل (Roadmap Checklist)

- [x] **المرحلة 0: تجهيز البيانات والتوثيق**
  - جمع ملفات PDF وExcel المصدرية في `data/raw/`.
  - توثيق الأرقام المستخرجة في `data/extracted/source_extracts.json`.
  - إعداد `config/fiscal_assumptions.json` و`eval/golden_set_schema.json` ووثائق المنهجية والتقييم.
- [x] **المرحلة 1: النواة الحسابية، التحقق، وFastAPI**
  - توحيد التوثيق والإعدادات وبناء `engine/fiscal_engine.py` و`engine/guardrail.py` و`api/main.py`.
- [x] **المرحلة 2: جدول العلاقات السببية، الـ Hybrid RAG، والمقارنة الزمنية**
  - بناء `config/causal_ontology.json` و`engine/causal_engine.py`.
  - بناء `rag/hybrid_retriever.py` و`engine/temporal_comparator.py`.
  - اجتياز اختبارات `GS-003` و`GS-004` وكشف الفجوات المعرفية (`17 passed`).
- [x] **المرحلة 3A: مولّد التقرير الرسمي، المحرر الجزئي، وتكامل الـ Guardrail**
  - بناء `engine/report_synthesizer.py`:
    - توليد التقرير السياساتي الرسمي مقسّماً إلى **7 كتل مستقلة** (`executive_summary`, `recent_developments`, `temporal_comparison`, `fiscal_implications`, `scenarios`, `knowledge_gaps`, `recommendations`) بوضع القوالب الحتمية (`Deterministic Template Mode`) مع دعم `llm_client=None`.
    - إدراج وسوم المصدر (`[مستخرج من مصدر رسمي]`, `[محسوب برمجياً - Python]`, `[افتراض قابل للتعديل]`) وأرقام الصفحات تلقائياً.
    - فحص كل كتلة عبر `verify_report_numbers` وحجب أي قسم يحوي أرقاماً غير موثقة (`hallucination_flag=True`) مع تسجيل تنبيه `guardrail_block_alert` في `audit_log.jsonl`.
    - بناء المحرر الجزئي `edit_section` بالإجراءات (`shorten`, `deepen`, `custom_note`) مع حفظ `before_hash` و`after_hash` في `audit_log.jsonl`.
  - إضافة نقاط FastAPI الجديدة (`POST /reports/generate`, `POST /reports/edit-section`, `GET /audit/logs`) وتحديث `docs/API_AND_DATA_CONTRACT.md`.
  - كتابة وتشغيل اختبارات `tests/test_reports.py` (**25 اختباراً ناجحاً** إجمالاً).
- [ ] **المرحلة 3B: الواجهة التفاعلية (Frontend / Dashboard) وتقييم Golden Set الكامل** *(الخطوة القادمة)*
  - بناء واجهة المستخدم التفاعلية لعرض السيناريوهات، المسار السببي، المقارنة الزمنية، محرر الكتل السبع، ولوحة حوكمة `audit_log.jsonl`.
  - استكمال باقي عناصر `eval/golden_set_schema.json` وتشغيل التقييم النهائي.

---

## Next Session Handoff (نقطة التسليم للجلسة القادمة)

### 1. الملفات الجاهزة والمختبرة الآن
- `engine/report_synthesizer.py` — توليد التقرير ذي الـ 7 كتل والمحرر الجزئي المحروس بـ `Guardrail` وقارئ سجل الحوكمة `read_audit_logs`.
- `engine/fiscal_engine.py`, `engine/causal_engine.py`, `engine/temporal_comparator.py`, `engine/guardrail.py`, `rag/hybrid_retriever.py` — جميع محركات الخلفية مكتملة.
- `api/main.py` — **10 نقاط نهاية FastAPI** جاهزة وموثقة في `docs/API_AND_DATA_CONTRACT.md`.
- `tests/` (`test_engine.py`, `test_rag_and_temporal.py`, `test_reports.py`) — **25 اختباراً آلياً ناجحاً**.

### 2. البيانات التي ما زالت `PROXY` أو `FALLBACK_ASSUMPTION` أو `NEEDS_INPUT` في `config/fiscal_assumptions.json`
- `interest_payments_budget`: `value = null`, `status = NEEDS_INPUT` (البديل النشط: `interest_payments_proxy = 2298.0` بحالة `PROXY`).
- `variable_rate_debt_share`: `value = null`, `status = FALLBACK_ASSUMPTION`, `fallback_value = 0.5`.
- `budget_reference_rate`: `value = 4.0`, `status = NEEDS_INPUT`.
- معاملات `elasticities` الموسومة `PLACEHOLDER` أو `USER_PROVIDED_UNVERIFIED`.

### 3. المهمة التالية مباشرة
البدء في **المرحلة 3B**: بناء الواجهة الأمامية التفاعلية (Frontend) لربط نقاط FastAPI العشر (شريط تعديل الافتراضات، رسوم السيناريوهات، تتبع السببية، المحرر الجزئي للتقارير، وسجل الحوكمة `GET /audit/logs`) واستكمال تقييم `Golden Set`.
