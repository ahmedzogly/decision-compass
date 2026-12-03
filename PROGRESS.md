# سجل التقدم والتسليم (`PROGRESS.md`)

## الحالة العامة

- **المرحلة الحالية المكتملة:** المرحلة 5 — ربط مزودي LLM بالمحرر الجزئي تحت Guardrail مع اختبار حي ناجح بمزوّد `SovereignEG/Qwen3.8-27B-FP8`.
- **حالة الاختبارات الآلية (آخر تشغيل):** `py -3.13 -m pytest -v` ← **44 passed, 6 xfailed, 0 failed** من أصل 50 اختباراً، مع تحذير Deprecation واحد من توافق Starlette/AnyIO.
- **آخر تقييم Golden Set:** `py -3.13 eval/run_evaluation.py` ← **20/20 PASS**؛ الدقة الرقمية **100%**، إسناد المصادر **100% (14/14)**، هلوسة الحساب **0.0%**، ومتوسط التنفيذ والتوليد **2.81 ms/سؤال**.
- **اختبار مزود LLM حي:** نجح الاختبار الحي مع مزوّد `SovereignEG/Qwen3.8-27B-FP8` على تحرير فقرة `fiscal_implications` (`shorten`) مع `0` إعادات لـ Guardrail واجتياز فحص الأرقام (`hallucination_flag=False`). لم تُستخدم مفاتيح API حقيقية في المستودع.
- **نطاق الـ MVP النشط:** مساران رأسيان (`oil_to_budget` و`rates_to_debt_service`) مع واجهة عربية لأشرطة السيناريوهات والمقارنة الزمنية ومحرر التقرير وسجل الحوكمة.
- **حزمة تحسينات الواجهة والتنسيق (منجزة):** تعديل `ui/app.py` و`engine/report_synthesizer.py` حسب المواصفات أدناه، جميع الاختبارات 35/35 ناجحة.
- **التحقق التشغيلي والبصري (مكتمل):** اختبار حي ناجح مع مزود SovereignEG، مراجعة بصريّة كاملة لواجهة Streamlit، وتلميع نهائي للمخططات والتنسيق، وإصلاح خطأ `sankey.node.line.color` في `ui/app.py` (استبدال `transparent` بـ `rgba(0,0,0,0)` لتوافق Plotly)، وإزالة خاصية `font` غير المدعومة من `sankey.node` ونقل إعدادات الخط إلى `textfont={"size": 13, "color": "#FFFFFF"}` على مستوى `go.Sankey`. خط الأساس اليدوي لـ `Time-to-Brief` لا يزال تقديرياً/استرشادياً ولم يُقَس زمنياً بعد.

## التحسينات المطبقة في هذه الجلسة

### عرض المقارنة الزمنية في الواجهة
- عُدّل `ui/app.py` لعرض كل مؤشر في قسم ذي إطار بعرض الصفحة بدلاً من تجميع المؤشرات في ثلاثة أعمدة ضيقة؛ بقيت بطاقات 2024 و2026 والفجوة أفقية داخل كل قسم.
- التحقق: `py -3.13 -m compileall -q ui/app.py` ناجح، وفحص صحة Streamlit أعاد `200 ok`.

### تقوية Guardrail واختبارات Red-Team
- عُدّل `engine/guardrail.py` لإخفاء السنوات ومراجع الصفحات والجداول والأقسام/التقارير قبل استخراج الأرقام، مع حماية الأجزاء العشرية من المطابقة العرضية كسنوات.
- شُدّد تفاوت النسب: حدّ للتفاوت المباشر `0.01`، ومطابقة الكسر بتفاوت يتناسب مع الإعداد ولا يتجاوز `0.01` مطلقاً أو `0.5%` نسبياً.
- نتيجة Red-Team: **9 passed و6 xfailed و0 failed**. نجح RT-02 في حجب `64%` مقابل `0.6`، ونجح RT-11 في تجاهل السنوات ومراجع الجدول/الصفحة. RT-03 أصبح `xfail` كما هو متوقع: استبعاد السنة يزيل الرفض العرضي، لكن التحقق من صحة ربط الرقم بالسنة يظل قصوراً دلالياً.
- نتيجة المجموعة الكاملة: **44 passed و6 xfailed و0 failed**. تقييم Golden Set: **20/20 PASS**، وهلوسة حسابية **0.0%**.

### `ui/app.py`
1. **التخطيط والأرقام:** بطاقات KPI موزعة على صفين (2×2) بدلاً من صف واحد؛ العجز كنسبة من الناتج بخانتين عشريتين (`5.07%`); الفوائد إلى الإيرادات كنسبة مئوية بخانة عشرية واحدة (`56.7%`).
2. **عناوين التبويبات:** مختصرة لتظهر كاملة (`١. السيناريوهات`، `٢. المقارنة الزمنية`، `٣. التقرير والمحرر`، `٤. الحوكمة`).
3. **اتجاه JSON:** قاعدة CSS تفرض `direction: ltr; text-align: left;` على `st.json`, `pre`, `code` فقط.
4. **صندوق Guardrail:** `st.expander(..., expanded=False)` مغلق افتراضياً.
5. **مهلة الاتصال وفصل الأخطاء:** `timeout=65.0` لطلب `POST /reports/edit-section`؛ فصل `httpx.TimeoutException` عن `httpx.ConnectError` مع رسالة واضحة («انتهت مهلة انتظار نموذج الذكاء الاصطناعي...»).
6. **مؤشر التحميل:** `st.spinner("جارٍ إعادة الصياغة عبر النموذج اللغوي وفحص الهلوسة...")` أثناء استدعاء التحرير.
7. **مخططات Sankey:** الارتفاع `420`، `node.pad=22`، `font.size=13` باللون الأبيض بدون حدود، ولون الروابط `rgba(160, 174, 192, 0.25)` لتمييز النصوص العربية على الخلفية الداكنة.

### `engine/report_synthesizer.py`
1. **تنسيق النسب المئوية:** دالة `_fmt_pct()` تُقرب جميع النسب المئوية في نص التقرير إلى خانتين عشريتين (مثل `5.51%` بدل `5.5066%`)، مع الحفاظ على توافق الأرقام مع `verify_report_numbers` ضمن `tolerance=0.05` — جميع الكتل السبع تجتاز الفحص بـ `hallucination_flag == False`.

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
- [x] **التحقق التشغيلي والبصري** (مكتمل)
  - اختبار حي ناجح مع مزود `SovereignEG/Qwen3.8-27B-FP8` على تحرير فقرة `fiscal_implications` (`shorten`): `0` إعادات لـ Guardrail، `hallucination_flag=False`.
  - مراجعة بصريّة كاملة لواجهة Streamlit مع FastAPI قيد التشغيل.
  - خط الأساس اليدوي لـ `Time-to-Brief` لا يزال تقديرياً/استرشادياً ولم يُقَس زمنياً بعد.

---

## Next Session Handoff (نقطة التسليم للجلسة القادمة)

### 1. الملفات الجاهزة والمختبرة الآن
- `ui/app.py` — لوحة Streamlit/Plotly بأربع تبويبات، RTL، ومقارنة زمنية معروضة في أقسام بعرض الصفحة؛ وطلبات `httpx` مع معالجة واضحة لغياب Backend، ومخططات Sankey مصقولة (`height=420`، `node.pad=22`، `font.size=13` أبيض، روابط `rgba(160, 174, 192, 0.25)`).
- `engine/report_synthesizer.py` — توليد التقرير ذي الـ 7 كتل والمحرر الجزئي المحروس بـ `Guardrail` وقارئ سجل الحوكمة `read_audit_logs`، مع تنسيق النسب المئوية عبر `_fmt_pct()`.
- `engine/fiscal_engine.py`, `engine/causal_engine.py`, `engine/temporal_comparator.py`, `engine/guardrail.py`, `rag/hybrid_retriever.py` — محركات الخلفية.
- `api/main.py` — **12 نقطة نهاية FastAPI**، بما فيها `/llm/status` و`/guardrail/gs-005`، موثقة في `docs/API_AND_DATA_CONTRACT.md`.
- `README.md` و`requirements.txt` و`.env.example` — تعليمات التشغيل وإعداد مزودي LLM والاعتماديات.
- `eval/golden_set_schema.json`, `eval/run_evaluation.py`, `eval/EVALUATION_RESULTS.md` — Golden Set مكتمل ومحرك التقييم وتقرير النتائج.
- `tests/test_evaluation.py` — اختبار اكتمال التغطية وعدم تراجع نتائج المجموعة الذهبية.
- `engine/llm_client.py` و`tests/test_llm_integration.py` — مزود موحد واختبارات mock للنجاح وإعادة المحاولة وfallback وانقطاع الاتصال.
- `tests/` (`test_engine.py`, `test_evaluation.py`, `test_llm_integration.py`, `test_rag_and_temporal.py`, `test_reports.py`, `test_guardrail_redteam.py`) — آخر تشغيل: **44 passed, 6 xfailed, 0 failed**.

### 2. البيانات التي ما زالت `PROXY` أو `FALLBACK_ASSUMPTION` أو `NEEDS_INPUT` في `config/fiscal_assumptions.json`
- `interest_payments_budget`: `value = null`, `status = NEEDS_INPUT` (البديل النشط: `interest_payments_proxy = 2298.0` بحالة `PROXY`).
- `variable_rate_debt_share`: `value = null`, `status = FALLBACK_ASSUMPTION`, `fallback_value = 0.5`.
- `budget_reference_rate`: `value = 4.0`, `status = NEEDS_INPUT`.
- معاملات `elasticities` الموسومة `PLACEHOLDER` أو `USER_PROVIDED_UNVERIFIED`.

### 3. المهمة التالية مباشرة
- معالجة حدود Red-Team المتبقية ذات `xfail(strict=True)`: RT-03 (مطابقة الرقم بسنة/مؤشر التقرير)، RT-04 (نسبة مقابل نقطة مئوية)، RT-05 (الوحدات)، RT-10 (الإشارة)، RT-12 (الأرقام العربية المكتوبة بالحروف)، وRT-15 (وسوم المصدر).
- إصلاح RT-02 وRT-11 متحقق حالياً؛ حافظ على اختبارات التقريب العشري ومرجعيات الجداول والصفحات عند أي تعديل لاحق.
