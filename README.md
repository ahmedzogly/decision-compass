# بوصلة القرار (Decision Compass — DEC-03)

منصة تحليل مالي واقتصادي حتمية (Deterministic Financial & Fiscal Simulation Engine) مبنية على مبدأ **صفر هلوسة حسابية (Zero-Hallucination)**: يُمنع إجراء أي عملية حسابية داخل النموذج اللغوي (LLM)، وتُنفَّذ جميع المعادلات في Python عبر إعدادات موثقة وقابلة للمراجعة، مع التحقق الحتمي من كل رقم مخرج ووسمه بمصدره.

---

## هيكل المشروع الحالي

```text
decision-compass/
├── api/                    # طبقة FastAPI (نقاط النهاية HTTP واستقبال الطلبات)
│   ├── __init__.py
│   └── main.py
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
├── eval/                   # مخطط وأسئلة التقييم المرجعية (Golden Set)
│   └── golden_set_schema.json
├── tests/                  # اختبارات pytest الآلية
│   └── test_engine.py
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

### 2. تشغيل خادم FastAPI محلياً

```powershell
uvicorn api.main:app --reload
```

بعد التشغيل، تتوفر وثائق OpenAPI التفاعلية على:
- `http://127.0.0.1:8000/docs`

### 3. تشغيل الاختبارات الآلية (`pytest`)

```powershell
python -m pytest -v
```

---

## نقاط FastAPI المتاحة حالياً

| الطريقة | المسار | الوصف |
|---|---|---|
| `GET` | `/assumptions` | عرض سجل الافتراضات الحالية وحالتها (`base_parameters`, `elasticities`, `scenarios`, `provenance_tags`, `engine_rules`) |
| `POST` | `/scenarios/oil` | تشغيل محاكاة مسار النفط (`oil_path`) لسعر برنت محدد مع دعم `overrides` |
| `POST` | `/scenarios/rates` | تشغيل محاكاة مسار الفائدة (`rate_path`) ثنائي القناة مع دعم `overrides` |
| `POST` | `/guardrail/verify-text` | التحقق الحتمي من جميع الأرقام والنسب داخل نص مولَّد ومقارنتها بالأرقام المسموح بها |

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
