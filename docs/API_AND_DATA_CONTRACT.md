# عقد واجهة البرمجة والبيانات (`API_AND_DATA_CONTRACT.md`)

يوثّق هذا الملف نقاط النهاية الفعلية في [api/main.py](file:///g:/decision-compass/api/main.py) وهيكل الاستجابات المرتبطة بـ [engine/fiscal_engine.py](file:///g:/decision-compass/engine/fiscal_engine.py)، [engine/causal_engine.py](file:///g:/decision-compass/engine/causal_engine.py)، [engine/temporal_comparator.py](file:///g:/decision-compass/engine/temporal_comparator.py)، [engine/report_synthesizer.py](file:///g:/decision-compass/engine/report_synthesizer.py)، [rag/hybrid_retriever.py](file:///g:/decision-compass/rag/hybrid_retriever.py)، و[engine/guardrail.py](file:///g:/decision-compass/engine/guardrail.py).

---

## 1. وسوم المصدر (`provenance_tags`)

تُعرَّف الوسوم في `config/fiscal_assumptions.json` وتُرفق بكل مخرج:
- `[مستخرج من مصدر رسمي]` — للبيانات المستخرجة الموثقة ذات الحالة `VERIFIED_FROM_UPLOADED_FILE` أو `VERIFIED_PUBLIC_REPORTS` واستشهادات التقارير الرسمية.
- `[محسوب برمجياً - Python]` — لمخرجات المعادلات الحسابية في `FiscalEngine` والفروق الزمنية والفجوات المعرفية في `TemporalComparator`.
- `[افتراض قابل للتعديل]` — للمعاملات ذات الحالة `PLACEHOLDER` أو `USER_PROVIDED_UNVERIFIED` أو `PROXY` أو `FALLBACK_ASSUMPTION` أو `NEEDS_INPUT` أو `DESIGN_DEFAULT` أو `DERIVED` أو `USER_OVERRIDE`.

---

## 2. نقاط النهاية (Endpoints)

### `GET /assumptions`

يعرض سجل الافتراضات الحالية وحالتها كما هو محمّل من `config/fiscal_assumptions.json`.

---

### `GET /llm/status`

يعيد حالة إعداد مزوّد محرر الفقرات فقط، دون مفاتيح أو أسرار. تكون `status` إما `active` أو `deterministic_only`؛ وتعني `active` أن العميل مهيأ محلياً ولا تمثل فحصاً لاتصال الخدمة البعيدة.

```json
{"provider": "deterministic", "model": null, "status": "deterministic_only"}
```

أو عند تهيئة مزوّد:

```json
{"provider": "sovereigneg", "model": "default", "status": "active"}
```

---

### `POST /scenarios/oil`

يشغّل محاكاة مسار الطاقة (`oil_path`) لسعر برنت محدد، مع دعم تمرير `overrides` لحظية لأي معامل يحمل `editable_assumption: true`.

**مثال الطلب:**
```json
{
  "brent_usd": 110,
  "overrides": {
    "pass_through_ratio": 0.0
  }
}
```

**مثال الاستجابة (`200 OK`):**
```json
{
  "track": "oil_path",
  "brent_usd": 110.0,
  "delta_subsidy": 140.0,
  "delta_revenue": 10.5,
  "delta_deficit": 129.5,
  "deficit_pct_gdp": 5.5066,
  "unit": "EGP_bn",
  "provenance_tag": "[محسوب برمجياً - Python]",
  "assumptions_used": { "..." : "..." },
  "overrides_applied": { "pass_through_ratio": 0.0 },
  "warnings": []
}
```

---

### `POST /scenarios/rates`

يشغّل محاكاة مسار الفائدة (`rate_path`) ثنائي القناة (الخارجية + المحلية).

**مثال الطلب:**
```json
{
  "global_rate_pct": 5.25,
  "overrides": null
}
```

**مثال الاستجابة (`200 OK`):**
```json
{
  "track": "rate_path",
  "global_rate_pct": 5.25,
  "delta_rate_pp": 1.25,
  "delta_external": 14.595,
  "delta_domestic": 23.667,
  "delta_interest": 38.262,
  "interest_to_revenue": 0.576286,
  "unit": "EGP_bn",
  "provenance_tag": "[محسوب برمجياً - Python]",
  "assumptions_used": { "..." : "..." },
  "overrides_applied": {},
  "warnings": [ "..." ]
}
```

---

### `GET /causal/trace`

يتتبع الأثر السببي من متغير عالمي (مثل `سعر برنت` أو `الفائدة العالمية`) عبر `config/causal_ontology.json` حتى بنود الموازنة المصرية (`GET /causal/trace?node=سعر برنت&max_depth=4`).

---

### `POST /rag/search`

يبحث هجيناً (BM25 + تطابق دلالي محلي) في البيانات الموثقة ومقتطفات تقارير IMF مع تصفية إلزامية بالـ Metadata (`issuer`, `target_year`, `doc_date`, `page`) وحفظ `pdf_page` و`printed_page`.

---

### `POST /compare/temporal`

يقارن تقديرين زمنيين لنفس `target_year` في Python، ويرفق الاستشهادات الرسمية (`pdf_page` و`printed_page`)، ويكشف الفجوات المعرفية تلقائياً (مثل فارق عجز الموازنة في IMF `-7.0%` مقابل هدف الموازنة المعلن `-4.9%`).

---

### `POST /reports/generate`

يبني التقرير السياساتي الرسمي لوزارة المالية مقسّماً إلى **7 كتل مستقلة** (`executive_summary`, `recent_developments`, `temporal_comparison`, `fiscal_implications`, `scenarios`, `knowledge_gaps`, `recommendations`) مع فحص `verify_report_numbers` لكل كتلة على حدة.

**مثال الطلب:**
```json
{
  "track": "both",
  "overrides": {
    "pass_through_ratio": 0.0
  }
}
```

**مثال الاستجابة (`200 OK`):**
```json
{
  "track": "both",
  "generated_at": "2026-11-28T12:25:00+00:00",
  "mode": "deterministic_template",
  "section_order": [
    "executive_summary",
    "recent_developments",
    "temporal_comparison",
    "fiscal_implications",
    "scenarios",
    "knowledge_gaps",
    "recommendations"
  ],
  "sections": {
    "executive_summary": {
      "section_id": "executive_summary",
      "title_ar": "الملخص التنفيذي",
      "content": "في مسار الطاقة لعام 2026/27، وبالمقارنة مع سعر برنت المرجعي في الموازنة البالغ 75 دولار/برميل [مستخرج من مصدر رسمي]...",
      "blocked": false,
      "hallucination_flag": false,
      "guardrail": {
        "passed": true,
        "hallucination_flag": false,
        "extracted_count": 10,
        "extracted_numbers": [2026.0, 27.0, 75.0, 85.0, 37.0, 110.0, 129.5, 5.5066],
        "ungrounded_numbers": []
      },
      "last_edit_action": null,
      "last_user_note": null,
      "generation_mode": null,
      "llm_provider": null,
      "llm_model": null,
      "guardrail_retries": 0
    }
  },
  "overall_guardrail_passed": true,
  "overrides_applied": { "pass_through_ratio": 0.0 },
  "allowed_numbers": [ "..." ],
  "grounded_context": { "..." : "..." }
}
```

---

### `POST /reports/edit-section`

يعدّل قسماً واحداً فقط من التقرير (`shorten`, `deepen`, أو `custom_note`) دون المساس بالأقسام الستة الأخرى. يُستخدم مزوّد LLM إذا كان مهيأً؛ ويمر النص عبر `verify_report_numbers` قبل قبوله، مع محاولة تصحيح واحدة ثم fallback حتمي عند استمرار الأرقام غير الموثقة أو تعذر الاتصال. يعيد الرد وضع التوليد والمزوّد والنموذج وعدد محاولات Guardrail.

**مثال الطلب:**
```json
{
  "report_state": { "..." : "..." },
  "section_id": "recommendations",
  "action": "custom_note",
  "user_note": "إعطاء أولوية للتنسيق الشهري مع لجنة تسعير المواد البترولية."
}
```

**مثال الاستجابة (`200 OK`):**
```json
{
  "section_id": "recommendations",
  "updated_section": {
    "section_id": "recommendations",
    "title_ar": "التوصيات السياساتية",
    "content": "...\nملاحظة توجيهية محررة: إعطاء أولوية للتنسيق الشهري مع لجنة تسعير المواد البترولية.",
    "blocked": false,
    "hallucination_flag": false,
    "guardrail": {
      "passed": true,
      "hallucination_flag": false,
      "extracted_count": 5,
      "extracted_numbers": [15.84, 4.0, 2.92, 0.342, 4.9],
      "ungrounded_numbers": []
    },
    "last_edit_action": "custom_note",
    "last_user_note": "إعطاء أولوية للتنسيق الشهري مع لجنة تسعير المواد البترولية.",
    "generation_mode": "deterministic_fallback",
    "llm_provider": "deterministic",
    "llm_model": null,
    "guardrail_retries": 0
  },
  "guardrail": {
    "passed": true,
    "hallucination_flag": false,
    "extracted_count": 5,
    "extracted_numbers": [15.84, 4.0, 2.92, 0.342, 4.9],
    "ungrounded_numbers": []
  },
  "generation_mode": "deterministic_fallback",
  "llm_provider": "deterministic",
  "llm_model": null,
  "guardrail_retries": 0,
  "fallback_reason": null,
  "audit_entry": {
    "timestamp": "2026-11-28T12:26:00+00:00",
    "action": "edit_section",
    "section_id": "recommendations",
    "edit_action": "custom_note",
    "user_note": "إعطاء أولوية للتنسيق الشهري مع لجنة تسعير المواد البترولية.",
    "before_hash": "a1b2c3d4e5f60718",
    "after_hash": "9f8e7d6c5b4a3210",
    "hallucination_flag": false,
    "generation_mode": "deterministic_fallback",
    "llm_provider": "deterministic",
    "llm_model": null,
    "guardrail_retries": 0,
    "fallback_reason": null
  }
}
```

---

### `GET /audit/logs`

يعيد آخر العمليات المسجلة في `audit_log.jsonl` (افتراضياً آخر `20` عملية، الأحدث أولاً) لعرضها في واجهة الحوكمة (`GET /audit/logs?limit=20`).

**مثال الاستجابة (`200 OK`):**
```json
{
  "count": 2,
  "logs": [
    {
      "timestamp": "2026-11-28T12:26:00+00:00",
      "action": "edit_section",
      "section_id": "recommendations",
      "edit_action": "custom_note",
      "before_hash": "a1b2c3d4e5f60718",
      "after_hash": "9f8e7d6c5b4a3210",
      "hallucination_flag": false
    },
    {
      "timestamp": "2026-11-28T12:25:00+00:00",
      "action": "generate_report",
      "track": "both",
      "mode": "deterministic_template",
      "overall_guardrail_passed": true,
      "sections_count": 7
    }
  ]
}
```

---

### `POST /guardrail/verify-text`

يتحقق من جميع الأرقام والنسب في `generated_text` (بعد توحيد الأرقام العربية `٠–٩` إلى `0–9`) ويقارنها بقائمة `allowed_numbers` ضمن `tolerance`.

---

### `GET /guardrail/gs-005`

يعيد فحص حالة GS-005 من بيانات `data/extracted/source_extracts.json` مباشرةً عبر `verify_table_integrity`: القراءة المعكوسة (68,722 مليون دولار) تُرفض بسبب فشل المطابقة الإجمالية وفحص FX/RTL، بينما القراءة الموثقة (78,579 مليون دولار) تجتاز الفحص. يتضمن الرد مرجع الصفحة (`pdf_page`, `printed_page`) وحالتي Guardrail للعرض في لوحة الحوكمة.

---

## 3. استيعاب ملفات الجداول والاعتماد البشري

مسار الاستيعاب إضافي ومعزول عن نقاط المحرك الرسمية وRAG. تحفظ الحالات والصفوف والحزم المعتمدة في قاعدة SQLite المحلية `data/fiscal_store.db`؛ ولا تُتاح للمحركات أو اللقطات إلا الصفوف الموجودة في `approved_observations` بحالة `APPROVED` عبر `ApprovedDataRepository`. لا تُدمج الحزم المرفوعة تلقائياً في `source_extracts.json` أو `FiscalEngine` أو المقارنة الزمنية أو التقارير. إعدادات الحدود قابلة للضبط عبر `INGEST_MAX_FILE_BYTES` (افتراضياً 5 MiB)، و`INGEST_MAX_ROWS` (2000)، و`INGEST_MAX_UNCOMPRESSED_BYTES` (20 MiB).

كل قيمة مالية تُقرأ وتُراجع باستخدام `Decimal` وتُعاد في JSON كنص عشري. تفاوت Cross-footing هو `0.01`. يقبل CSV ترميزات `utf-8-sig` و`utf-8` و`cp1256`، ويقبل XLSX ورقة واحدة دون خلايا صيغ. ترفض الملفات التالفة، الامتدادات الأخرى، أسماء المسارات غير الآمنة، تجاوزات الأحجام/الصفوف، والفواصل العددية الغامضة. تحفظ عمليات التخزين ذرياً، وتُسجل أحداث الاستيعاب في سلسلة `AuditTrail` القائمة دون تسجيل محتوى الصفوف. تستخدم قاعدة البيانات وضع WAL والمفاتيح الأجنبية ومهلة انتظار 5000 ms؛ تحفظ المبالغ والفوارق كـ `TEXT` عشري دقيق.

### `POST /ingest/upload`

طلب `multipart/form-data` بالحقول: `file` (CSV أو XLSX)، `vintage_id`, `accounting_basis`, `source_name`, و`actor`. حالة الحزمة ونتائج المطابقة تحددها الخوادم فقط؛ لا تُقبل حقول حالة أو فروق أو استثناءات من العميل.

```json
{
  "batch_id": "uuid-hex",
  "filename": "valid_fiscal_nov2026.csv",
  "file_sha256": "...",
  "vintage_id": "NOV-2026-v1",
  "accounting_basis": "cash",
  "source_name": "وزارة المالية",
  "status": "VERIFIED",
  "rows": [{"row_id": "row-0001", "value": "60", "unit": "EGP million"}],
  "cross_footing": [{"check_type": "vertical", "computed_sum": "100", "reported_total": "100", "delta": "0.00", "passed": true}],
  "exceptions": [],
  "verification_passed": true
}
```

يكون الرد `EXCEPTION_PENDING` إذا وجد استثناء، بما في ذلك `FOOTNOTE_REVIEW`. أخطاء نوع الملف أو الحدود أو الأرشيف تُعاد كـ `400` أو `413` مع `detail.code` و`detail.message`. رموز التحقق تتضمن `VERTICAL_SUM_MISMATCH`, `HORIZONTAL_SUM_MISMATCH`, `INVALID_NUMBER`, `AMBIGUOUS_NUMBER_FORMAT`, `FORMULA_CELL_UNSUPPORTED`, `DUPLICATE_ROW_ID`, `INCONSISTENT_GROUP_UNIT`, `MULTIPLE_TOTAL_ROWS`, و`FOOTNOTE_REVIEW`.

### `GET /ingest/batches` و`GET /ingest/batches/{batch_id}`

يعيدان قائمة الحزم المنتظرة أو تفاصيل حزمة واحدة مع الصفوف المطبَّعة والاستثناءات الخادمية. الحزم المرفوضة أو المعتمدة تبقى في القائمة لأغراض التدقيق، لكنها حالات نهائية.

### `POST /ingest/batches/{batch_id}/resolve`

يقبل JSON بالشكل التالي:

```json
{
  "action": "edit_and_reverify",
  "actor": "reviewer@example.test",
  "reason": "تصحيح إجمالي المصدر",
  "updated_rows": [{"row_id": "total", "value": "78579"}]
}
```

الإجراءات هي `edit_and_reverify` و`approve` و`reject`. التعديل يشغّل فحصاً كاملاً جديداً في الخادم ويمحو نتيجة التحقق السابقة؛ القيم المعدّلة يمكن إرسالها كنص عشري أو رقم JSON وتحوّل فوراً إلى `Decimal`. دورة الحالات القانونية هي `UPLOADED` إلى `VERIFIED` أو `EXCEPTION_PENDING`، ثم `APPROVED` أو `REJECTED`. لا يسمح الاعتماد بوجود أي استثناء حظر، ولا يمكن تجاوز استثناء رقمي أو بنيوي. الاستثناء النصي الوحيد القابل للتجاوز هو `FOOTNOTE_REVIEW` بشرط `reason` غير فارغ، ويسجّل حدث `INGEST_FOOTNOTE_OVERRIDE`. الإجراء على حالة نهائية يعيد `409`، ومحاولة اعتماد غير مستوفية للشروط تعيد `400`.

### `GET /ingest/approved`

يعيد السجلات التي اعتمدها الخادم فقط، مع مرشحي `vintage_id` و`ref_period` الاختياريين. يتضمن كل صف الهوية السداسية `metric_id`, `ref_period`, `vintage_id`, `status`, `accounting_basis`, `unit`، وقيم الصف، بالإضافة إلى `batch_id`, `approved_by`, و`approved_at`. الاعتماد يسجل في `AuditTrail` بأحداث `INGEST_UPLOAD`, `INGEST_RESOLVE_EDIT`, `INGEST_FOOTNOTE_OVERRIDE`, `INGEST_APPROVE`, و`INGEST_REJECT`؛ لا يحتوي سجل التدقيق على مصفوفات الصفوف أو القيم المالية الكاملة.
