# بوصلة القرار (Decision Compass — DEC-03)

منصة تحليل مالي واقتصادي حتمية (Deterministic Financial & Fiscal Simulation Engine) مبنية على مبدأ **صفر هلوسة حسابية (Zero-Hallucination)**: يُمنع إجراء أي عملية حسابية داخل النموذج اللغوي (LLM)، وتُنفَّذ جميع المعادلات في Python عبر إعدادات موثقة وقابلة للمراجعة، مع التحقق الحتمي من كل رقم مخرج ووسمه بمصدره.

---

## هيكل المشروع الحالي

```text
decision-compass/
├── api/                    # طبقة FastAPI (نقاط النهاية HTTP واستقبال الطلبات)
│   ├── __init__.py
│   └── main.py
├── ui/                     # لوحة Streamlit عربية تفاعلية متصلة بـ FastAPI
│   └── app.py
├── config/                 # إعدادات الافتراضات والمعادلات المالية المعتمدة
│   └── fiscal_assumptions.json
├── data/                   # البيانات المصدرية والمستخرجة
│   ├── raw/                # ملفات PDF و Excel الأصلية (تقارير المالية العامة وIMF)
│   └── extracted/
│       └── source_extracts.json
├── docs/                   # التوثيق المعماري، السيناريوهات، إطار التقييم، والعقود
│   ├── API_AND_DATA_CONTRACT.md
│   ├── CODING_STANDARDS.md
│   ├── DECISIONS_LOG.md
│   ├── EVALUATION_FRAMEWORK.md
│   ├── PROPOSAL_MVP_V2.md
│   └── SCENARIOS_AND_ASSUMPTIONS.md
├── engine/                 # المحرك والعملاء والحارس وسجل التدقيق
│   ├── audit_trail.py      # سلسلة JSONL من نوع tamper-evident
│   ├── fiscal_engine.py    # محرك السيناريوهات وسجل التشغيل
│   ├── guardrail.py        # الأرقام والقطبية الاتجاهية
│   ├── llm_client.py       # عميل LLM اختياري مع وضع حتمي
│   └── report_synthesizer.py # التقرير الرسمي والمحرر الجزئي
├── eval/                   # Golden Set وRed-Team
│   ├── golden_set_schema.json
│   ├── redteam_cases.json
│   ├── run_evaluation.py
│   └── EVALUATION_RESULTS.md
├── scripts/
│   └── tamper_demo.py      # عرض كشف العبث على نسخة مؤقتة
├── tests/                  # اختبارات pytest الآلية
│   ├── test_audit_chain.py
│   ├── test_engine.py
│   ├── test_evaluation.py
│   └── test_guardrail_redteam.py
├── AGENTS.md               # الدليل الموحد لأي وكيل برمجي أو نموذج لغوي
├── CLAUDE.md               # مرجع مختصر يشير إلى AGENTS.md
├── PROGRESS.md             # سجل التقدم وحالة التسليم بين الجلسات
├── requirements.txt        # حزم Python المطلوبة
├── .env.example            # إعدادات مزودي LLM (بلا مفاتيح حقيقية)
└── .gitignore
```

---

## المعمارية الحالية المبنية فعلياً — MVP v0.3.1

الاستخراج من المستندات يدوي ومراجع إلى `source_extracts.json`؛ لا يوجد مسار رفع أو استخراج آلي في MVP.

```mermaid
flowchart TD
    Analyst["Policy analyst"] --> UI["Streamlit interface"]
    UI --> API["FastAPI twelve endpoints"]
    API --> Engine["FiscalEngine"]
    API --> Compare["Temporal comparator"]
    API --> Reports["Report synthesizer"]
    Reports --> Guard["Number and polarity guard"]
    Reports --> LLM["Optional text editor"]
    LLM --> Guard
    Sources["Source documents"] --> Manual["Manual extraction"]
    Manual --> JSON["source_extracts JSON"]
    JSON --> RAG["Local hybrid retrieval"]
    API --> Audit["AuditTrail SHA256 chain"]
    Audit --> Ledger["JSONL audit log"]
    Audit --> Head["Captured session head"]
```

## المعمارية المستقبلية — Phase 2 Blueprint

```mermaid
flowchart TD
    Sources["Source PDFs and Excel"] --> Docling["Docling tables"]
    Sources --> Vision["Qwen VL review"]
    Docling --> Human["Human verification"]
    Vision --> Human
    Human --> Facts["Bitemporal financial facts"]
    Facts --> Store["Approved fact store"]
    Store --> Qdrant["Qdrant retrieval"]
    Analyst["Policy analyst"] --> Planner["Query Planner"]
    Planner --> Shield["Three layer Fail Closed shield"]
    Shield --> Evaluator["Safe expression evaluator"]
    Evaluator --> Engine["FiscalEngine functions"]
    Evaluator --> Shock["Shock zero check"]
    Shock --> AST["AST Gate sandbox"]
    Engine --> Review["Human approval"]
    AST --> Review
    Review --> Draft["SANDBOX DRAFT"]
    Draft --> Promote["Equation promotion"]
    Promote --> Engine
    Engine --> Alerts["Event driven alerts"]
    Audit["WORM HSM and Row Level RBAC"] --> Shield
    Glossary["Sovereign bilingual glossary"] --> Shield
```

> لم يُتحقق من صياغة Mermaid آلياً؛ انتهت مهلة تشغيل `npx @mermaid-js/mermaid-cli`.

### نتائج التشغيل الفعلية في هذه الجلسة

| الفحص | النتيجة الفعلية |
|---|---|
| `py -3.13 -m pytest -v` بعد فحص القطبية | 60 passed، 6 xfailed، 0 failed. |
| Red-Team المحدد | 17 passed و6 xfailed من 23 اختباراً؛ لا توجد XPASS(strict). |
| `py -3.13 eval/run_evaluation.py` | Golden Set: 20/20 PASS؛ numerical accuracy 100.0%، citation grounding 100.0%، calculation hallucination 0.0%، ومتوسط 3.21 ms للسؤال في التشغيل النهائي. |
| سجل التدقيق المحلي عند الفحص | valid؛ 979 legacy و90 chained من أصل 1069 قيداً في اللقطة النهائية. |
| Red-Team حي | لم يُشغّل؛ لم تتوفر `SOVEREIGNEG_API_KEY` أو `OPENAI_API_KEY` أو `OPENROUTER_API_KEY`. لا توجد نصوص LLM حية محفوظة في المستودع أو سجل التدقيق. |
| `py -3.13 scripts/tamper_demo.py` | النسخة قبل التلاعب صالحة؛ بعد تعديل قيد السلسلة الأخير `valid=False` عند `first_broken_index=1068`؛ `original_unchanged=true`. |

هذه نتائج تشغيل محدد، وليست وعد أداء أو نتيجة اختبار حي لمزوّد LLM. لا يتوفر خط أساس يدوي لحساب خفض `Time-to-Brief`.

### 1. تفعيل البيئة الافتراضية وتثبيت الحزم

على Windows (PowerShell):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

لإعداد مزوّد LLM، انسخ `.env.example` إلى `.env` إذا لم يكن لديك ملف موجود. الوضع الافتراضي `deterministic`؛ لا تضع مفاتيح حقيقية في المستودع. الإعدادات المدعومة:

| `LLM_PROVIDER` | المتطلبات |
|---|---|
| `sovereigneg` | `OPENAI_API_KEY`؛ عنوان افتراضي `https://backend.sovereigneg.com/v1` والنموذج `default` |
| `ollama` | خدمة محلية على `http://localhost:11434/v1`؛ لا يحتاج مفتاحاً خارجياً |
| `openrouter` | `OPENROUTER_API_KEY`؛ يستخدم `qwen/qwen-2.5-72b-instruct` افتراضياً |
| `deterministic` | قوالب محلية بلا اتصال بمزوّد LLM، وهو الوضع عند غياب المفاتيح وفي الاختبارات |

يمكن تجاوز النموذج عبر `LLM_MODEL` وعناوين SovereignEG/Ollama عبر متغيرات `.env.example`. يستخدم LLM للمحرر الجزئي فقط؛ كل فقرة تمر عبر Guardrail، مع محاولة تصحيح واحدة ثم fallback حتمي عند فشل التحقق أو الاتصال. افحص التهيئة عبر `GET /llm/status`.

### 2. تشغيل Backend وFrontend محلياً

شغّل الخادم والواجهة في نافذتي طرفية منفصلتين من مجلد المشروع بعد تفعيل البيئة الافتراضية.

**النافذة الأولى — Backend (FastAPI):**
```powershell
uvicorn api.main:app --reload
```

**النافذة الثانية — Frontend (Streamlit):**
```powershell
streamlit run ui/app.py
```

تتصل الواجهة افتراضياً بـ `http://127.0.0.1:8000`، وتعرض وثائق FastAPI على `http://127.0.0.1:8000/docs` وواجهة Streamlit على الرابط الذي يطبعه الأمر (عادةً `http://localhost:8501`). عند تغيير عنوان الـ API، عيّن متغير البيئة `DECISION_COMPASS_API_URL` قبل تشغيل الواجهة. على Windows استخدم `start.bat` لتشغيل الخادمين وفتح الواجهة، و`stop.bat` لإيقاف العمليتين اللتين بدأهما المشروع.

### 3. تشغيل التقييم المرجعي والاختبارات الآلية

شغّل المجموعة الذهبية ذات الأسئلة العشرين (FiscalEngine، TemporalComparator، HybridRetriever، وGuardrail):

```powershell
py -3.13 eval/run_evaluation.py
```

تُحفظ النتائج التفصيلية تلقائياً في [eval/EVALUATION_RESULTS.md](eval/EVALUATION_RESULTS.md). عند تغيير افتراضات المحرك عن قصد، يمكن إعادة توليد القيم المرجعية المحسوبة عبر FiscalEngine ثم إعادة التقييم:

```powershell
py -3.13 eval/run_evaluation.py --refresh-computed-expectations
py -3.13 eval/run_evaluation.py
```

شغّل مجموعة اختبارات الانحدار كاملة:

```powershell
py -3.13 -m pytest -v
```

آخر تقييم شُغّل في هذه الجلسة: **20/20 PASS**، دقة رقمية **100.0%**، إسناد للمصادر **100.0%**، ومعدل هلوسة حسابية **0.0%**. بلغ متوسط التنفيذ والتوليد الحتمي **3.21 ms** لكل سؤال في ذلك التشغيل؛ لا يتوفر خط أساس يدوي لحساب نسبة خفض Time-to-Brief.

تحقق تكامل المرحلة 5: **35 اختباراً ناجحاً** (`py -3.13 -m pytest -v`). تم إجراء اختبار حي ناجح مع مزود `SovereignEG/Qwen3.8-27B-FP8` على تحرير فقرة `fiscal_implications` (`shorten`) مع `0` إعادات لـ Guardrail واجتياز فحص الأرقام (`hallucination_flag=False`). اختبارات الوحدة لا تزال تستخدم mocks فقط؛ لم تُستخدم مفاتيح API حقيقية في المستودع.

---

## نقاط FastAPI المتاحة حالياً

| الطريقة | المسار | الوصف |
|---|---|---|
| `GET` | `/assumptions` | عرض سجل الافتراضات والسيناريوهات ووسوم المصدر |
| `POST` | `/scenarios/oil` | تشغيل محاكاة مسار النفط مع `overrides` |
| `POST` | `/scenarios/rates` | تشغيل محاكاة مسار الفائدة ثنائي القناة مع `overrides` |
| `GET` | `/causal/trace` | تتبع المسار السببي من المتغيرات العالمية إلى بنود الموازنة |
| `POST` | `/compare/temporal` | مقارنة تقديرات التقارير الزمنية وكشف الفجوات |
| `POST` | `/reports/generate` | توليد التقرير الرسمي ذي الكتل السبع وفحص Guardrail |
| `POST` | `/reports/edit-section` | تحرير كتلة واحدة مع Guardrail وإمكانية LLM/Fallback |
| `GET` | `/llm/status` | عرض مزوّد التحرير ووضعه دون كشف مفاتيح |
| `GET` | `/audit/logs` | عرض أحدث العمليات مع `chain_valid` ورأس السلسلة وعدد القيود المتسلسلة |
| `GET` | `/guardrail/gs-005` | تشغيل عرض الخطأ الصامت والتحقق من سلامة الجدول |
| `POST` | `/guardrail/verify-text` | التحقق من أرقام النص مقابل قائمة الأرقام الموثقة |
| `POST` | `/rag/search` | البحث المحلي في البيانات والمقتطفات المصدرية |

للتفاصيل الكاملة وأمثلة الطلب والاستجابة، راجع [docs/API_AND_DATA_CONTRACT.md](docs/API_AND_DATA_CONTRACT.md).

عند استخدام `SovereignEG` أو `OpenRouter`، يُرسل نص القسم والسياق الموثق وملاحظة المستخدم إلى المزوّد المختار؛ استخدم `Ollama` للمعالجة المحلية أو الوضع الحتمي للبيانات التي لا ينبغي إرسالها خارج البيئة.

---

## روابط التوثيق السريعة

- **التسليم والحالة الحالية:** [PROGRESS.md](PROGRESS.md)
- **دليل الوكلاء والنماذج اللغوية:** [AGENTS.md](AGENTS.md)
- **القرارات المعمارية والمالية (ADRs، ومنها ADR-005 لتكامل LLM):** [docs/DECISIONS_LOG.md](docs/DECISIONS_LOG.md)
- **معايير الكود والاختبار:** [docs/CODING_STANDARDS.md](docs/CODING_STANDARDS.md)
- **عقد الـ API والبيانات:** [docs/API_AND_DATA_CONTRACT.md](docs/API_AND_DATA_CONTRACT.md)
- **السيناريوهات والافتراضات:** [docs/SCENARIOS_AND_ASSUMPTIONS.md](docs/SCENARIOS_AND_ASSUMPTIONS.md)
- **إطار التقييم والـ Guardrail:** [docs/EVALUATION_FRAMEWORK.md](docs/EVALUATION_FRAMEWORK.md)
- **قرار تكامل مزودات LLM:** [docs/DECISIONS_LOG.md](docs/DECISIONS_LOG.md) — ADR-005
- **المجموعة الذهبية:** [eval/golden_set_schema.json](eval/golden_set_schema.json)
- **نتائج التقييم الآلي:** [eval/EVALUATION_RESULTS.md](eval/EVALUATION_RESULTS.md)
- **خطة Red-Team وحالاتها:** [docs/GUARDRAIL_REDTEAM_PLAN.md](docs/GUARDRAIL_REDTEAM_PLAN.md) · [eval/redteam_cases.json](eval/redteam_cases.json)
- **المقترح المحدث MVP v0.3.1 وPhase 2:** [docs/PROPOSAL_MVP_V2.md](docs/PROPOSAL_MVP_V2.md)
