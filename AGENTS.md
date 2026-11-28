# الدليل الموحد للوكلاء والنماذج اللغوية (`AGENTS.md`)

هذا الملف هو المرجع الإلزامي لأي وكيل برمجي أو نموذج لغوي (Claude, Gemini, Cursor, Copilot, Local LLMs) يعمل على مشروع **بوصلة القرار (DEC-03)**.

---

## 1. القواعد الصارمة (Non-Negotiable Rules)

1. **مبدأ صفر هلوسة (Zero-Hallucination):**
   - يُمنع إجراء أي عملية حسابية داخل الـ LLM أو كتابة أرقام ناتجة يدوياً في التقارير.
   - كل الحسابات المالية والاقتصادية تتم حصراً في Python عبر `engine/fiscal_engine.py` اعتماداً على `config/fiscal_assumptions.json`.

2. **حماية الأرقام الموثقة:**
   - لا تغيّر أي أرقام موثقة في `data/extracted/source_extracts.json` أو `config/fiscal_assumptions.json` دون طلب صريح من المستخدم.
   - أي تعديلات تجريبية أو لحظية للمستخدم تُمرَّر عبر `overrides` في الذاكرة فقط دون تعديل ملفات الإعدادات الأصلية.

3. **إلزامية وسوم المصدر (`provenance_tags`):**
   كل رقم مخرج يجب أن يحمل أحد الوسوم المعتمدة في `config/fiscal_assumptions.json`:
   - `[مستخرج من مصدر رسمي]`
   - `[محسوب برمجياً - Python]`
   - `[افتراض قابل للتعديل]`

4. **التحقق الحتمي (Deterministic Guardrail):**
   - كل جدول مستخرج من PDF عربي يجب أن يمر عبر `verify_table_integrity` (Cross-footing + فحص FX/RTL).
   - كل نص مولَّد يحتوي على أرقام يجب أن يمر عبر `verify_report_numbers` في `engine/guardrail.py`.

5. **إلزامية الاختبار قبل التسليم:**
   - أي تعديل أو إضافة في `engine/` أو `api/` أو `config/` يجب أن يسبقه أو يلحقه تشغيل `python -m pytest -v` والتأكد من نجاح كل الاختبارات قبل اعتبار المهمة منتهية.

6. **تحديث سجل التقدم:**
   - في نهاية كل جلسة عمل أو مرحلة، يجب تحديث `PROGRESS.md` ليعكس الحالة الفعلية، نتائج الاختبارات، وقسم `Next Session Handoff`.

---

## 2. البنية المعمارية للمستودع

- `engine/`: النواة الحسابية (`fiscal_engine.py`) والتحقق (`guardrail.py`). لا يحتوي على أي كود HTTP.
- `api/`: تغليف FastAPI (`main.py`) يربط الطلبات بـ `FiscalEngine` و`guardrail`.
- `config/`: مصدر الحقيقة للمعاملات والمرونات والسيناريوهات (`fiscal_assumptions.json`).
- `data/`: المستندات الخام (`raw/`) والمستخرجات الموثقة (`extracted/source_extracts.json`).
- `eval/`: مخطط وأمثلة التقييم المرجعي (`golden_set_schema.json`).
- `tests/`: اختبارات `pytest` (`test_engine.py`).
- `docs/`: التوثيق المعماري ومعايير الكود وعقود الـ API.

---

## 3. المراجع الأساسية قبل البدء

- اقرأ `PROGRESS.md` لمعرفة آخر حالة ونقطة الاستئناف.
- اقرأ `docs/CODING_STANDARDS.md` قبل كتابة أي كود جديد.
- اقرأ `docs/DECISIONS_LOG.md` لفهم سبب اختيار المسارين، القناة المحلية للفائدة، وقواعد الـ RTL/FX.
