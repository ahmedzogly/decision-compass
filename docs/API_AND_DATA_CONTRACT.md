# عقد واجهة البرمجة والبيانات (`API_AND_DATA_CONTRACT.md`)

يوثّق هذا الملف نقاط النهاية الفعلية في [api/main.py](file:///g:/decision-compass/api/main.py) وهيكل الاستجابات المرتبطة بـ [engine/fiscal_engine.py](file:///g:/decision-compass/engine/fiscal_engine.py) و[engine/guardrail.py](file:///g:/decision-compass/engine/guardrail.py).

---

## 1. وسوم المصدر (`provenance_tags`)

تُعرَّف الوسوم في `config/fiscal_assumptions.json` وتُرفق بكل مخرج:
- `[مستخرج من مصدر رسمي]` — للبيانات ذات الحالة `VERIFIED_FROM_UPLOADED_FILE` أو `VERIFIED_PUBLIC_REPORTS`.
- `[محسوب برمجياً - Python]` — لمخرجات المعادلات الحسابية في `FiscalEngine`.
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

**استجابة الخطأ (`400 Bad Request`):** تُعاد عند تمرير معامل غير معروف أو غير قابل للتعديل أو قيمة مفقودة بحالة `NEEDS_INPUT`.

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
  "warnings": [
    "Parameter 'budget_reference_rate' has status=NEEDS_INPUT; using provisional value 4.0.",
    "Parameter 'variable_rate_debt_share' is null (FALLBACK_ASSUMPTION); using fallback 0.5."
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

عند وجود رقم غير موثق في النص، تصبح `passed: false` و`hallucination_flag: true` وتُدرج الأرقام المخالفة في `ungrounded_numbers`.
