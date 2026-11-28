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
├── engine/                 # النواة الحسابية وأداة التحقق الحتمي
│   ├── __init__.py
│   ├── fiscal_engine.py    # محرك السيناريوهات (مسار النفط + مسار الفائدة) وسجل المراجعة
│   └── guardrail.py        # فحص سلامة الجداول (Cross-footing / FX RTL) والتحقق من النصوص
├── eval/                   # المجموعة الذهبية ومحرك التقييم الآلي
│   ├── golden_set_schema.json
│   ├── run_evaluation.py
│   └── EVALUATION_RESULTS.md
├── tests/                  # اختبارات pytest الآلية
│   ├── test_engine.py
│   └── test_evaluation.py
├── AGENTS.md               # الدليل الموحد لأي وكيل برمجي أو نموذج لغوي
├── CLAUDE.md               # مرجع مختصر يشير إلى AGENTS.md
├── PROGRESS.md             # سجل التقدم وحالة التسليم بين الجلسات
├── requirements.txt        # حزم Python المطلوبة
└── .gitignore
```

---

## التثبيت والتشغيل المحلي السريع

### 1. تفعيل البيئة الافتراضية وتثبيت الحزم

على Windows (PowerShell):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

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

تتصل الواجهة افتراضياً بـ `http://127.0.0.1:8000`، وتعرض وثائق FastAPI على `http://127.0.0.1:8000/docs` وواجهة Streamlit على الرابط الذي يطبعه الأمر (عادةً `http://localhost:8501`). عند تغيير عنوان الـ API، عيّن متغير البيئة `DECISION_COMPASS_API_URL` قبل تشغيل الواجهة.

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

آخر تقييم: **20/20 PASS**، دقة رقمية **100%**، إسناد للمصادر **100%**، ومعدل هلوسة حسابية **0%**. بلغ متوسط التنفيذ والتوليد الحتمي **2.91 ms** لكل سؤال في ذلك التشغيل؛ لا يتوفر خط أساس يدوي لحساب نسبة خفض Time-to-Brief.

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
| `POST` | `/reports/edit-section` | تحرير كتلة واحدة وتسجيل التعديل |
| `GET` | `/audit/logs` | عرض أحدث عمليات التوليد والتحرير |
| `GET` | `/guardrail/gs-005` | تشغيل عرض الخطأ الصامت والتحقق من سلامة الجدول |
| `POST` | `/guardrail/verify-text` | التحقق من أرقام النص مقابل قائمة الأرقام الموثقة |
| `POST` | `/rag/search` | البحث المحلي في البيانات والمقتطفات المصدرية |

للتفاصيل الكاملة وأمثلة الطلب والاستجابة، راجع [docs/API_AND_DATA_CONTRACT.md](docs/API_AND_DATA_CONTRACT.md).

---

## روابط التوثيق السريعة

- **التسليم والحالة الحالية:** [PROGRESS.md](PROGRESS.md)
- **دليل الوكلاء والنماذج اللغوية:** [AGENTS.md](AGENTS.md)
- **القرارات المعمارية والمالية (ADRs):** [docs/DECISIONS_LOG.md](docs/DECISIONS_LOG.md)
- **معايير الكود والاختبار:** [docs/CODING_STANDARDS.md](docs/CODING_STANDARDS.md)
- **عقد الـ API والبيانات:** [docs/API_AND_DATA_CONTRACT.md](docs/API_AND_DATA_CONTRACT.md)
- **السيناريوهات والافتراضات:** [docs/SCENARIOS_AND_ASSUMPTIONS.md](docs/SCENARIOS_AND_ASSUMPTIONS.md)
- **إطار التقييم والـ Guardrail:** [docs/EVALUATION_FRAMEWORK.md](docs/EVALUATION_FRAMEWORK.md)
- **المجموعة الذهبية:** [eval/golden_set_schema.json](eval/golden_set_schema.json)
- **نتائج التقييم الآلي:** [eval/EVALUATION_RESULTS.md](eval/EVALUATION_RESULTS.md)
