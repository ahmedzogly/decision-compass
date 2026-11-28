# سجل التقدم والتسليم (`PROGRESS.md`)

## الحالة العامة

- **المرحلة الحالية المكتملة:** المرحلة 5 — ربط مزودي LLM بالمحرر الجزئي تحت Guardrail؛ بقي اختبار اتصال يدوي بمزوّد حقيقي ومراجعة الواجهة بصرياً.
- **حالة الاختبارات الآلية:** `py -3.13 -m pytest -v` ← **35 passed** (`9` في `tests/test_engine.py` + `2` في `tests/test_evaluation.py` + `7` في `tests/test_llm_integration.py` + `9` في `tests/test_rag_and_temporal.py` + `8` في `tests/test_reports.py`). ظهر تحذير Deprecation واحد من توافق Starlette/AnyIO.
- **آخر تقييم Golden Set:** `py -3.13 eval/run_evaluation.py` ← **20/20 PASS**؛ الدقة الرقمية **100%**، إسناد المصادر **100% (14/14)**، هلوسة الحساب **0.0%**، ومتوسط التنفيذ والتوليد **2.91 ms/سؤال**.
- **اختبار مزود LLM حي:** لم يُرسل طلب خارجي؛ اختبارات المرحلة 5 تستخدم OpenAI SDK mock ولا تحتاج مفتاحاً حقيقياً.
- **نطاق الـ MVP النشط:** مساران رأسيان (`oil_to_budget` و`rates_to_debt_service`) مع واجهة عربية لأشرطة السيناريوهات والمقارنة الزمنية ومحرر التقرير وسجل الحوكمة.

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
- [x] **المرحلة 3B-UI: الواجهة التفاعلية (Streamlit + Plotly)**
  - إنشاء `ui/app.py` بأربع تبويبات RTL للسيناريوهات والسببية، المقارنة الزمنية، محرر التقرير ذي الكتل السبع، والحوكمة.
  - ربط التفاعلات بنقاط FastAPI عبر `httpx`، وتمرير sliders كـ `overrides` دون تعديل ملفات الافتراضات.
  - إضافة `GET /guardrail/gs-005` ليعرض نتائج `verify_table_integrity` من بيانات المصدر، وتوثيقه واختباره.
  - إضافة الاعتماديات وتعليمات تشغيل Backend وFrontend في `README.md` (**26 اختباراً ناجحاً**).
- [x] **المرحلة 4: استكمال المجموعة الذهبية ومحرك التقييم الآلي**
  - استكمال `eval/golden_set_schema.json` إلى 20 سؤالاً (10 للطاقة و10 للفائدة؛ 7 مقارنة زمنية و7 استخراج و6 سيناريوهات).
  - بناء `eval/run_evaluation.py` لتشغيل FiscalEngine وTemporalComparator وHybridRetriever وGuardrail وتصدير `eval/EVALUATION_RESULTS.md`.
  - النتائج: 20/20 PASS، Numerical Accuracy 100%، Citation Grounding 100%، Calculation Hallucination Rate 0.0%، ومتوسط 2.91 ms/سؤال.
  - إضافة اختبارين في `tests/test_evaluation.py`؛ اجتاز كامل pytest **28 اختباراً**.
- [x] **المرحلة 5: ربط LLM بالمحرر الجزئي وحارس الهلوسة**
  - بناء `engine/llm_client.py` لمزودي SovereignEG وOllama وOpenRouter مع وضع حتمي آمن.
  - تمرير تحرير LLM عبر `verify_report_numbers`، محاولة تصحيح واحدة للأرقام المرفوضة، ثم fallback حتمي مع توثيق المزوّد والنموذج والمحاولات.
  - إضافة `GET /llm/status`، شارات الوضع في المحرر، `.env.example`، وADR-005.
  - إضافة 7 اختبارات mock؛ اجتاز كامل pytest **35 اختباراً**.
- [ ] **التحقق التشغيلي والبصري** *(الخطوة القادمة)*
  - إعداد مزوّد في بيئة آمنة وإجراء اختبار اتصال يدوي؛ لا تستخدم مفاتيح حقيقية في الاختبارات.
  - مراجعة الواجهة مع FastAPI قيد التشغيل وجمع خط أساس يدوي لـ Time-to-Brief.

---

## Next Session Handoff (نقطة التسليم للجلسة القادمة)

### 1. الملفات الجاهزة والمختبرة الآن
- `ui/app.py` — لوحة Streamlit/Plotly بأربع تبويبات، RTL، وطلبات `httpx` مع معالجة واضحة لغياب Backend.
- `engine/report_synthesizer.py` — توليد التقرير ذي الـ 7 كتل والمحرر الجزئي المحروس بـ `Guardrail` وقارئ سجل الحوكمة `read_audit_logs`.
- `engine/fiscal_engine.py`, `engine/causal_engine.py`, `engine/temporal_comparator.py`, `engine/guardrail.py`, `rag/hybrid_retriever.py` — محركات الخلفية.
- `api/main.py` — **12 نقطة نهاية FastAPI**، بما فيها `/llm/status` و`/guardrail/gs-005`، موثقة في `docs/API_AND_DATA_CONTRACT.md`.
- `README.md` و`requirements.txt` و`.env.example` — تعليمات التشغيل وإعداد مزودي LLM والاعتماديات.
- `eval/golden_set_schema.json`, `eval/run_evaluation.py`, `eval/EVALUATION_RESULTS.md` — Golden Set مكتمل ومحرك التقييم وتقرير النتائج.
- `tests/test_evaluation.py` — اختبار اكتمال التغطية وعدم تراجع نتائج المجموعة الذهبية.
- `engine/llm_client.py` و`tests/test_llm_integration.py` — مزود موحد واختبارات mock للنجاح وإعادة المحاولة وfallback وانقطاع الاتصال.
- `tests/` (`test_engine.py`, `test_evaluation.py`, `test_llm_integration.py`, `test_rag_and_temporal.py`, `test_reports.py`) — **35 اختباراً آلياً ناجحاً**.

### 2. البيانات التي ما زالت `PROXY` أو `FALLBACK_ASSUMPTION` أو `NEEDS_INPUT` في `config/fiscal_assumptions.json`
- `interest_payments_budget`: `value = null`, `status = NEEDS_INPUT` (البديل النشط: `interest_payments_proxy = 2298.0` بحالة `PROXY`).
- `variable_rate_debt_share`: `value = null`, `status = FALLBACK_ASSUMPTION`, `fallback_value = 0.5`.
- `budget_reference_rate`: `value = 4.0`, `status = NEEDS_INPUT`.
- معاملات `elasticities` الموسومة `PLACEHOLDER` أو `USER_PROVIDED_UNVERIFIED`.

### 3. المهمة التالية مباشرة
إجراء اختبار حي اختياري لمزوّد LLM بعد إعداد `.env` في بيئة آمنة، ثم مراجعة الواجهة مع FastAPI وStreamlit وجمع baseline يدوي لمذكرة مماثلة.
