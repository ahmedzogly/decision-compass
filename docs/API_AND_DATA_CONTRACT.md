# عقد واجهة البرمجة والبيانات (`API_AND_DATA_CONTRACT.md`)

يوثّق هذا الملف نقاط النهاية الفعلية في [api/main.py](file:///g:/decision-compass/api/main.py) وهيكل الاستجابات المرتبطة بـ [engine/fiscal_engine.py](file:///g:/decision-compass/engine/fiscal_engine.py)، [engine/causal_engine.py](file:///g:/decision-compass/engine/causal_engine.py)، [engine/temporal_comparator.py](file:///g:/decision-compass/engine/temporal_comparator.py)، [rag/hybrid_retriever.py](file:///g:/decision-compass/rag/hybrid_retriever.py)، و[engine/guardrail.py](file:///g:/decision-compass/engine/guardrail.py).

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

**مثال الاستجابة (`200 OK`):**
```json
{
  "meta": {
    "project": "decision-compass-dec03",
    "version": "2.2.0",
    "currency": "EGP",
    "fiscal_year_label": "2026/2027"
  },
  "base_parameters": { "...": "..." },
  "elasticities": { "...": "..." },
  "scenarios": {
    "upside": { "brent_usd": 70, "global_rate_pct": 3.25, "fx_egp_usd": 48, "editable_assumption": true },
    "baseline": { "brent_usd": 85, "global_rate_pct": 4.0, "fx_egp_usd": 50, "editable_assumption": true },
    "downside": { "brent_usd": 110, "global_rate_pct": 5.25, "fx_egp_usd": 56, "editable_assumption": true }
  },
  "provenance_tags": {
    "official": "[مستخرج من مصدر رسمي]",
    "computed": "[محسوب برمجياً - Python]",
    "assumption": "[افتراض قابل للتعديل]"
  },
  "engine_rules": [ "..." ]
}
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
  "assumptions_used": {
    "budget_brent_price": {
      "value": 75,
      "unit": "USD/bbl",
      "status": "VERIFIED_PUBLIC_REPORTS",
      "provenance_tag": "[مستخرج من مصدر رسمي]"
    }
  },
  "overrides_applied": {
    "pass_through_ratio": 0.0
  },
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
  "assumptions_used": { "...": "..." },
  "overrides_applied": {},
  "warnings": [
    "Parameter 'budget_reference_rate' has status=NEEDS_INPUT; using provisional value 4.0.",
    "Parameter 'variable_rate_debt_share' is null (FALLBACK_ASSUMPTION); using fallback 0.5."
  ]
}
```

---

### `GET /causal/trace`

يتتبع الأثر السببي من متغير عالمي (مثل `سعر برنت` أو `الفائدة العالمية`) عبر `config/causal_ontology.json` حتى بنود الموازنة المصرية، مع ربط كل عقدة بمعاملاتها البرمجية.

**مثال الطلب:**
`GET /causal/trace?node=سعر برنت&max_depth=4`

**مثال الاستجابة (`200 OK`):**
```json
{
  "query_node": "سعر برنت",
  "resolved_start_node": "سعر برنت العالمي",
  "max_depth": 4,
  "tracks_involved": ["oil_to_budget"],
  "affected_nodes": [
    {
      "node": "فاتورة دعم المواد البترولية",
      "depth": 1,
      "from_node": "سعر برنت العالمي",
      "relation_id": "REL-004",
      "relation": "يزيد عبء الدعم المباشر لكل دولار إضافي في البرميل سنوياً",
      "track": "oil_to_budget",
      "step_direction": "positive",
      "cumulative_direction": "positive",
      "config_param_ref": "oil_subsidy_per_usd"
    }
  ],
  "edges_traversed": [ "..." ],
  "linked_config_parameters": {
    "oil_subsidy_per_usd": {
      "param_name": "oil_subsidy_per_usd",
      "value": 4.0,
      "unit": "EGP_bn per +1 USD/bbl per year",
      "status": "USER_PROVIDED_UNVERIFIED",
      "provenance_tag": "[افتراض قابل للتعديل]"
    }
  }
}
```

---

### `POST /rag/search`

يبحث هجيناً (BM25 + تطابق دلالي محلي) في البيانات الموثقة ومقتطفات تقارير IMF مع تصفية إلزامية بالـ Metadata (`issuer`, `target_year`, `doc_date`, `page`) وحفظ `pdf_page` و`printed_page`.

**مثال الطلب:**
```json
{
  "query": "دعم الوقود 2026/27",
  "issuer": "IMF",
  "target_year": "2026/27",
  "top_k": 3
}
```

**مثال الاستجابة (`200 OK`):**
```json
{
  "query": "دعم الوقود 2026/27",
  "filters": {
    "issuer": "IMF",
    "target_year": "2026/27",
    "doc_date": null,
    "page": null
  },
  "count": 3,
  "results": [
    {
      "chunk_id": "imf_report_24_98_fuel_subsidy_pct_gdp_2026_27",
      "score": 0.9412,
      "bm25_score": 6.214,
      "semantic_score": 0.412,
      "text": "IMF Country Report 24/98 (2024-04) — Table 3b ...",
      "metadata": {
        "issuer": "IMF",
        "doc_id": "IMF Country Report 24/98",
        "source_file": "1egyea2024001IMF Country Report No. 2498 — المراجعة الأولى والثانية لبرنامج مصر (أبريل 2024.pdf",
        "doc_date": "2024-04",
        "target_year": "2026/27",
        "page": 34,
        "pdf_page": 34,
        "printed_page": 30,
        "indicator": "fuel_subsidy_pct_gdp",
        "value": 1.0,
        "unit": "percent_of_GDP",
        "provenance_tag": "[مستخرج من مصدر رسمي]"
      }
    }
  ]
}
```

---

### `POST /compare/temporal`

يقارن تقديرين زمنيين لنفس `target_year` في Python، ويرفق الاستشهادات الرسمية (`pdf_page` و`printed_page`)، ويكشف الفجوات المعرفية تلقائياً (مثل فارق عجز الموازنة في IMF `-7.0%` مقابل هدف الموازنة المعلن `-4.9%`).

**مثال الطلب:**
```json
{
  "issuer": "IMF",
  "indicator": "overall_balance_pct_gdp",
  "target_year": "2026/27",
  "report_a": "IMF Country Report 24/98 (2024-04)",
  "report_b": "IMF Country Report 26/69 (2026-02)"
}
```

**مثال الاستجابة (`200 OK`):**
```json
{
  "issuer": "IMF",
  "indicator": "overall_balance_pct_gdp",
  "target_year": "2026/27",
  "estimate_a": -4.1,
  "estimate_b": -7.0,
  "gap": -2.9,
  "unit": "percent_of_GDP",
  "computed_provenance_tag": "[محسوب برمجياً - Python]",
  "citation_a": {
    "report_label": "IMF Country Report 24/98 (2024-04)",
    "doc_id": "IMF Country Report 24/98",
    "source_doc": "1egyea2024001IMF Country Report No. 2498 — المراجعة الأولى والثانية لبرنامج مصر (أبريل 2024.pdf",
    "doc_date": "2024-04",
    "target_year": "2026/27",
    "value": -4.1,
    "unit": "percent_of_GDP",
    "pdf_page": 34,
    "printed_page": 30,
    "provenance_tag": "[مستخرج من مصدر رسمي]"
  },
  "citation_b": {
    "report_label": "IMF Country Report 26/69 (2026-02)",
    "doc_id": "IMF Country Report 26/69",
    "source_doc": "002-article-A001-en.pdf",
    "doc_date": "2026-02",
    "target_year": "2026/27",
    "value": -7.0,
    "unit": "percent_of_GDP",
    "pdf_page": 28,
    "printed_page": 33,
    "provenance_tag": "[مستخرج من مصدر رسمي]"
  },
  "knowledge_gaps": [
    {
      "gap_type": "institutional_definition_gap",
      "indicator": "overall_balance_pct_gdp",
      "target_year": "2026/27",
      "external_issuer": "IMF",
      "external_estimate": -7.0,
      "domestic_benchmark_param": "deficit_pct_gdp_target",
      "domestic_benchmark_value": -4.9,
      "discrepancy_pp": -2.1,
      "unit": "percent_of_GDP",
      "provenance_tag": "[محسوب برمجياً - Python]",
      "explanation_ar": "تنبيه فجوة معرفية: يقدّر تقرير IMF Country Report 26/69 الرصيد الكلي لقطاع الموازنة لعام 2026/27 عند -7.0% من الناتج، بينما يستهدف البيان المالي المعلن عجزاً قدره -4.9% من الناتج (فارق -2.1 نقطة مئوية) بسبب اختلاف نطاق تغطية قطاع الموازنة وافتراضات الفوائد وسعر الصرف."
    }
  ]
}
```

---

### `POST /guardrail/verify-text`

يتحقق من جميع الأرقام والنسب في `generated_text` (بعد توحيد الأرقام العربية `٠–٩` إلى `0–9`) ويقارنها بقائمة `allowed_numbers` ضمن `tolerance`.

**مثال الطلب:**
```json
{
  "generated_text": "عند سعر برنت ١١٠ دولار، يرتفع العجز بمقدار ١٢٩٫٥ مليار جنيه.",
  "allowed_numbers": [110, 129.5],
  "tolerance": 0.05
}
```

**مثال الاستجابة (`200 OK`):**
```json
{
  "passed": true,
  "hallucination_flag": false,
  "extracted_count": 2,
  "extracted_numbers": [110.0, 129.5],
  "ungrounded_numbers": []
}
```
