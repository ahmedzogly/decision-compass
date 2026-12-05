# سجل التقدم والتسليم (`PROGRESS.md`)

## الحالة العامة

- **الحالة الحالية:** نواة MVP v0.3.1 محفوظة كما هي؛ أُغلق مسار الاستيعاب في commit `c5c3d68` على `feat/v0.4-ingestion`، ويجري تجهيز SQLite واللقطات على `feat/v0.4-sqlite-snapshots`.
- **خط الأساس قبل دفعة SQLite:** `py -3.13 -m pytest -v` ← **80 passed, 6 xfailed, 0 failed** من أصل 86 اختباراً، مع تحذير Deprecation واحد من توافق Starlette/AnyIO.
- **حالة الاختبارات الآلية بعد دفعة SQLite:** `py -3.13 -m pytest -v` ← **90 passed, 6 xfailed, 0 failed** من أصل 96 اختباراً، مع تحذير Deprecation واحد من توافق Starlette/AnyIO.
- **آخر تقييم Golden Set:** `py -3.13 eval/run_evaluation.py` ← **20/20 PASS**؛ الدقة الرقمية **100.0%**، إسناد المصادر **100.0%**، هلوسة الحساب **0.0%**، ومتوسط التنفيذ **7.77 ms/سؤال** في آخر تشغيل.
- **اختبار مزود LLM حي في هذه الجلسة:** لم يُشغّل؛ لم تتوفر `SOVEREIGNEG_API_KEY` أو `OPENAI_API_KEY` أو `OPENROUTER_API_KEY`. لم تُسجل نتائج حية غير منفذة.
- **نطاق الـ MVP النشط:** المساران الماليان الأصليان مع واجهة المقارنة والتقرير والحوكمة، إضافة إلى مسار استيعاب CSV/XLSX للمراجعة والاعتماد المنفصل.
- **حزمة تحسينات الواجهة والتنسيق (منجزة):** تعديل `ui/app.py` و`engine/report_synthesizer.py` حسب المواصفات أدناه، جميع الاختبارات 35/35 ناجحة.
- **التحقق التشغيلي والبصري (مكتمل):** اختبار حي ناجح مع مزود SovereignEG، مراجعة بصريّة كاملة لواجهة Streamlit، وتلميع نهائي للمخططات والتنسيق، وإصلاح خطأ `sankey.node.line.color` في `ui/app.py` (استبدال `transparent` بـ `rgba(0,0,0,0)` لتوافق Plotly)، وإزالة خاصية `font` غير المدعومة من `sankey.node` ونقل إعدادات الخط إلى `textfont={"size": 13, "color": "#FFFFFF"}` على مستوى `go.Sankey`. خط الأساس اليدوي لـ `Time-to-Brief` لا يزال تقديرياً/استرشادياً ولم يُقَس زمنياً بعد.

## سجل التحسينات والتجميد

### أدوات التشغيل المحلية على Windows
- أُضيف `start.bat` لتشغيل FastAPI وStreamlit على المنفذين 8000 و8501 وفتح الواجهة، و`stop.bat` لإيقاف العمليتين اللتين أدارتهما الأداة.
- يتولى `scripts/manage_services.ps1` فحص تعارض المنافذ، والتحقق من PID وسطر الأوامر قبل الإيقاف، وفحص صحة `/docs` و`/_stcore/health`؛ السجلات وملفات PID في `%TEMP%\decision-compass`.
- التحقق الفعلي: `start.bat` أعاد API وواجهة Streamlit بحالة HTTP 200؛ `stop.bat` أوقفهما وأصبح المنفذان فارغين؛ أُعيد تشغيل النظام وتركته يعمل.

### إغلاق الحزمة وتجميد نواة MVP v0.3.1
- أُضيف `engine/audit_trail.py` كسلسلة SHA-256 متسلسلة مع قفل لكل مسار، ودعم بادئة legacy دون إعادة كتابة القيود القديمة. يمرّر `ChainedAuditLogPath` كتابات الـ `FiscalEngine` القائمة إلى السلسلة من طبقتي API و`ReportSynthesizer` دون تعديل `engine/fiscal_engine.py`.
- تحقق سجل التطوير المحلي: `valid=True`، 979 قيداً legacy و90 قيداً متسلسلاً من أصل 1069.
- `py -3.13 scripts/tamper_demo.py`: النسخة المؤقتة بدأت صالحة؛ التعديل كُشف عند `first_broken_index=1068`، والملف الأصلي بقي دون تغيير.
- فحص القطبية directional heuristic: حالات Red-Team الجديدة حققت المتوقع؛ اختبار عدم الرفض الخاطئ مرّر كتل التقرير الحتمية السبع. لا توجد نصوص LLM حية محفوظة في المستودع أو السجل.
- بقيت حالات Red-Team الست RT-03 وRT-04 وRT-05 وRT-10 وRT-12 وRT-15 كـ `xfail(strict=True)`؛ لم تُرقَّ أي حالة.
- Mermaid: لم يُتحقق من الصياغة آلياً؛ انتهت مهلة `npx @mermaid-js/mermaid-cli`.
- لم تُعدّل `engine/fiscal_engine.py` أو الافتراضات المالية أو القيم المتوقعة في Golden Set، ولم تُضف تبعيات للكود.

### عرض المقارنة الزمنية في الواجهة
- عُدّل `ui/app.py` لعرض كل مؤشر في قسم ذي إطار بعرض الصفحة بدلاً من تجميع المؤشرات في ثلاثة أعمدة ضيقة؛ بقيت بطاقات 2024 و2026 والفجوة أفقية داخل كل قسم.
- التحقق: `py -3.13 -m compileall -q ui/app.py` ناجح، وفحص صحة Streamlit أعاد `200 ok`.

### تقوية Guardrail واختبارات Red-Team
- عُدّل `engine/guardrail.py` لإخفاء السنوات ومراجع الصفحات والجداول والأقسام/التقارير قبل استخراج الأرقام، مع حماية الأجزاء العشرية من المطابقة العرضية كسنوات.
- شُدّد تفاوت النسب: حدّ للتفاوت المباشر `0.01`، ومطابقة الكسر بتفاوت يتناسب مع الإعداد ولا يتجاوز `0.01` مطلقاً أو `0.5%` نسبياً.
- نتيجة Red-Team النهائية: **17 passed و6 xfailed و0 failed** من 23 اختباراً؛ RT-02 وRT-11 يمران، وجميع حالات القطبية الجديدة تطابق المتوقع. RT-03 يبقى قصوراً دلالياً بعد إزالة الرفض العرضي بسبب السنة.
- نتيجة المجموعة الكاملة: **60 passed و6 xfailed و0 failed**. تقييم Golden Set النهائي: **20/20 PASS**، وهلوسة حسابية **0.0%**، ومتوسط **3.21 ms/سؤال**.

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

### مسار v0.4 — استيعاب الجداول والاعتماد البشري
- أُنشئ `engine/ingestion.py` للتحليل الآمن CSV/XLSX، التحقق بـ`Decimal`، المطابقة الأفقية/العمودية، آلة الحالات والتخزين الذري المعزول. تبقى الحزم غير المعتمدة خارج مصدر البيانات الرسمي والمحركات وRAG والتقارير.
- أُضيفت خمس نقاط `/ingest/...`، عينتا CSV، وتبويب `٥. استيعاب واعتماد البيانات`؛ تُسجل أحداث المسار في سلسلة `AuditTrail` القائمة دون إرفاق بيانات الصفوف.
- أُضيفت `tests/test_ingestion.py` (20 اختباراً)، وتوثقت العقود الجديدة في `docs/API_AND_DATA_CONTRACT.md`.
- نتيجة التحقق الحالي على الفرع: `py_compile` ناجح؛ pytest **80 passed, 6 xfailed, 0 failed**؛ Golden Set **20/20 PASS** وهلوسة حسابية **0.0%**.
- أضيفت `openpyxl` لقراءة XLSX و`python-multipart` كاعتماد معلن لـFastAPI multipart؛ كانت `python-multipart` مثبتة محلياً لكنها غائبة من `requirements.txt`.
- هذه آلية مراجعة محلية أولية، وليست ادعاءً بالجاهزية الإنتاجية؛ يلزم قبل تشغيل واقعي مراجعة نموذج التهديد، سياسة الاحتفاظ والنسخ الاحتياطي، وإدارة تزامن متعددة العمال.

### اختبار مستقل لرؤية الصور (غير مدمج في التطبيق)
- أُضيف `scripts/test_vision_model.py` لإرسال صورة محلية إلى SovereignEG بطلب استخراج بصري يتضمن لون العمود الأطول، ثم إرسال طلب تحكم نصي بلا صورة للمقارنة. يحمّل `.env` من جذر المشروع؛ يمكن تعطيل طلب التحكم عبر `--image-only`.
- الاختبار الحي على `sample_table.png`: رد الصورة حدد العمود الأطول بالبرتقالي، بينما أعاد اختبار التحكم حقولًا فارغة؛ دليل عملي على وصول الصورة واستخدامها. لكن النموذج أخطأ في السنة، واسم فئة الاستهلاك، وقرأ `1.53` على أنها `1.43`؛ لا يُعتمد عليه لاستخراج الأرقام دون تحقق بشري.
- ظهر تحذير `python-dotenv` لتعذر تحليل السطر 4 في `.env`؛ نجح الطلب، لكن ينبغي تصحيح صيغة السطر (`KEY=value`) والتأكد من تحميل URL المقصود. لم تُعرض أي قيم سرية.
- التحقق المحلي عند إضافة الفاحص: `python -m compileall -q scripts/test_vision_model.py` و`python scripts/test_vision_model.py --help` ناجحان؛ pytest حينها أعاد **80 passed, 6 xfailed, 0 failed**.

### مسار v0.4.1 — SQLite واللقطات الحتمية
- أُضيف `engine/fiscal_store.py` بقاعدة `data/fiscal_store.db` وجداول `ingestion_batches`, `ingestion_rows`, `approved_observations`, و`simulation_snapshots`؛ كل اتصال يضبط WAL وforeign keys وbusy timeout، والقيم المالية نصوص `TEXT` دقيقة.
- نُقل تخزين `IngestionService` من ملفات JSON إلى SQLite، مع إبقاء مسارات `/ingest/...` وشكل البيانات وآلة الحالات و`AuditTrail` وفحوص `Decimal` دون تغيير. يتيح `db_path` عزل الاختبارات في `tmp_path`.
- أُضيف `engine/approved_repository.py` لقراءة `APPROVED` فقط، مع سجل مؤشرات بوحدات صريحة، ورفض المعرّفات والوحدات غير المدعومة ومنع دمج الأسس المحاسبية، واختيار النسخة الأحدث حتمياً.
- أُضيف `engine/snapshot_manager.py` لبناء وحفظ `SimulationSnapshot` من مخرجات Python فقط، ببصمات كلية وفرعية حتمية وبصمات ملفات المصدر وقائمة الحزم المعتمدة. لم تُضف نقاط واجهة أو استدعاءات LLM للقطات.
- أُضيفت اختبارات التخزين والمستودع واللقطات؛ المجموعة النهائية: **90 passed, 6 xfailed, 0 failed** من أصل 96 اختباراً. لم تُضف تبعيات.
- بقيت `engine/fiscal_engine.py`, `config/fiscal_assumptions.json`, `data/extracted/source_extracts.json`, `eval/golden_set_schema.json`, ووسم `v0.3.1-freeze` دون تعديل؛ لم يُمس مولّد التقرير أو التبويب الثالث في الواجهة.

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
- `engine/fiscal_store.py`, `engine/approved_repository.py`, `engine/snapshot_manager.py` — تخزين SQLite المحلي، قراءة المعتمد فقط، وإنشاء/استرجاع لقطات المحاكاة.
- `engine/ingestion.py` و`api/main.py` — تخزين استيعاب SQLite مع الحفاظ على نقاط `/ingest/...` وعزل `db_path` في الاختبارات.
- `tests/test_fiscal_store.py`, `tests/test_approved_repository.py`, `tests/test_snapshot_manager.py`, `tests/test_ingestion.py` — اجتازت المجموعة الشاملة **90 passed, 6 xfailed** من أصل 96 اختباراً.
- `ui/app.py` — لوحة Streamlit/Plotly بخمس تبويبات عربية RTL؛ أضيف تبويب استيعاب CSV/XLSX والمراجعة البشرية، مع إبقاء التبويبات الأربعة الأولى دون تعديل وظيفي.
- `engine/report_synthesizer.py` — توليد التقرير ذي الـ 7 كتل والمحرر الجزئي المحروس بـ `Guardrail` وقارئ سجل الحوكمة `read_audit_logs`، مع تنسيق النسب المئوية عبر `_fmt_pct()`.
- `engine/fiscal_engine.py`, `engine/causal_engine.py`, `engine/temporal_comparator.py`, `engine/guardrail.py`, `rag/hybrid_retriever.py` — محركات الخلفية.
- `api/main.py` — **17 نقطة نهاية FastAPI**: 12 الأصلية وخمس إضافية لمسار `/ingest/...`، موثقة في `docs/API_AND_DATA_CONTRACT.md`.
- `README.md` و`requirements.txt` و`.env.example` — تعليمات التشغيل وإعداد مزودي LLM والاعتماديات.
- `eval/golden_set_schema.json`, `eval/run_evaluation.py`, `eval/EVALUATION_RESULTS.md` — Golden Set مكتمل ومحرك التقييم وتقرير النتائج.
- `tests/test_evaluation.py` — اختبار اكتمال التغطية وعدم تراجع نتائج المجموعة الذهبية.
- `engine/llm_client.py` و`tests/test_llm_integration.py` — مزود موحد واختبارات mock للنجاح وإعادة المحاولة وfallback وانقطاع الاتصال.
- `engine/ingestion.py`, `tests/test_ingestion.py`, `data/samples/*.csv` — استيعاب CSV/XLSX مع اختبارات معزولة بـ`tmp_path` وعينتي عرض.
- `scripts/test_vision_model.py` — فاحص مستقل غير مدمج؛ اكتمل الاختبار الحي وأظهر استجابة بصرية مختلفة عن التحكم النصي، مع أخطاء استخراج رقمية ونصية تستلزم مراجعة بشرية.
- `tests/` — آخر تشغيل شامل: **90 passed, 6 xfailed, 0 failed** من أصل 96 اختباراً؛ Red-Team الستة المعروفة ما زالت `xfail(strict=True)`.

### 2. البيانات التي ما زالت `PROXY` أو `FALLBACK_ASSUMPTION` أو `NEEDS_INPUT` في `config/fiscal_assumptions.json`
- `interest_payments_budget`: `value = null`, `status = NEEDS_INPUT` (البديل النشط: `interest_payments_proxy = 2298.0` بحالة `PROXY`).
- `variable_rate_debt_share`: `value = null`, `status = FALLBACK_ASSUMPTION`, `fallback_value = 0.5`.
- `budget_reference_rate`: `value = 4.0`, `status = NEEDS_INPUT`.
- معاملات `elasticities` الموسومة `PLACEHOLDER` أو `USER_PROVIDED_UNVERIFIED`.

### 3. حدود معروفة بعد تجميد النواة
- القيود الستة المعلّمة `xfail(strict=True)`: RT-03 (السنة/الإصدار)، RT-04 (النسبة مقابل النقطة المئوية)، RT-05 (الوحدة)، RT-10 (الإشارة)، RT-12 (الأرقام المكتوبة بالحروف)، وRT-15 (وسم المصدر).
- سلسلة التدقيق تكشف التعديل والحذف من الوسط وتبديل الترتيب، لكنها لا تكشف حذف الذيل أو استبدال الملف بسلسلة أعيد حسابها؛ يجب حفظ رأسها خارجياً عند بدء العرض.
- فحص القطبية heuristic لصيغ محددة فقط؛ الحالات غير الحاسمة تمر وتُسجل في `polarity_unchecked`.
- نواة MVP مجمدة عند v0.3.1؛ أي تعديل لاحق يحتاج دورة تغيير واختبار مستقلة.
- اختبار الرؤية الحي أثبت استجابة مشروطة بالصورة، لكنه كشف أخطاء OCR (السنة والفئة والقيمة)؛ لا تدمج استخراج الأرقام قبل إضافة تحقق مرجعي ومراجعة بشرية. أصلح صيغة السطر 4 في `.env` لأن `python-dotenv` لم يستطع تحليله.
