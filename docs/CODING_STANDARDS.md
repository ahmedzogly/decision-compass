# معايير الكود والعمل البرمجي (`CODING_STANDARDS.md`)

تُطبَّق هذه المعايير على جميع المساهمات البرمجية في مشروع **بوصلة القرار (DEC-03)**.

---

## 1. بيئة Python والكتابة النوعية

- **الإصدار المستهدف:** Python 3.11+ (المشروع يعمل حالياً على Python 3.13).
- **Type Hints:** إلزامية في جميع توقيعات الدوال، المعاملات، والقيم المرجعة (`from __future__ import annotations`).
- **Pydantic v2:** تُعرَّف عقود البيانات والطلبات والمخرجات المهيكلة باستخدام `pydantic.BaseModel` للتحقق الصارم من الأنواع والقيم.

---

## 2. فصل المسؤوليات (Separation of Concerns)

| الطبقة / المجلد | المسؤولية | قيود |
|---|---|---|
| `engine/` | المنطق الحسابي الحتمي (`fiscal_engine.py`) والتحقق (`guardrail.py`) | لا يحتوي على أي كود HTTP أو FastAPI أو منطق عرض |
| `api/` | تغليف FastAPI (`main.py`) والتحقق من طلبات HTTP وتحويل `ValueError` إلى `HTTPException(400)` | لا يحتوي على معادلات مالية مباشرة |
| `config/` | ملفات الإعدادات والمعاملات (`fiscal_assumptions.json`) | لا يُعدَّل برمجياً أثناء التشغيل؛ التعديلات اللحظية عبر `overrides` في الذاكرة فقط |
| `tests/` | اختبارات `pytest` (`test_engine.py`) | تستخدم مسارات معزولة (`tmp_path`) لسجل المراجعة حتى لا تلوّث بيئة العمل |

---

## 3. تسجيل المراجعة (Audit Trail)

- كل عملية محاكاة ناجحة في `FiscalEngine` (`run_oil_scenario`, `run_rate_scenario`) يجب أن تسجّل سطراً في `audit_log.jsonl` بصيغة JSON Lines يحتوي على:
  - `timestamp` (بتوقيت UTC ISO 8601)
  - `action`
  - `inputs`
  - `overrides_applied`
  - `outputs`

---

## 4. التعامل مع الأخطاء (Error Handling)

- **معاملات `NEEDS_INPUT`:** إذا كان أي معامل مطلوب للمسار النشط يحمل قيمة `null` وليس له `fallback_value` بحالة `FALLBACK_ASSUMPTION`، يتوقف المحرك فوراً برفع `ValueError` واضح يحدد اسم المعامل وحالته.
- **التعديلات غير المصرح بها (`overrides`):** أي محاولة لتمرير معامل غير موجود أو يحمل `editable_assumption: false` ترفع `ValueError`.
- **طبقة API:** تُحوَّل أخطاء التحقق المنطقي (`ValueError`) إلى استجابة `400 Bad Request` برسالة واضحة.

---

## 5. سياسة الاختبارات

- **قاعدة إلزامية:** لا يُقبل أي تعديل في `engine/` أو `api/` أو `config/fiscal_assumptions.json` دون تغطية باختبار `pytest` يثبت صحة الحسابات أو قواعد التحقق.
- الأمر المعتمد للتحقق:
  ```powershell
  python -m pytest -v
  ```
