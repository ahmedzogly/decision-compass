# قواعد مشروع بوصلة القرار (DEC-03)

> **المرجع الأساسي الموحد:** التزم بجميع القواعد والتعليمات الواردة في [`AGENTS.md`](AGENTS.md) قبل تنفيذ أي مهمة في هذا المستودع.

ملخص سريع:
- كل الحسابات تتم في Python (`engine/fiscal_engine.py`) عبر `config/fiscal_assumptions.json`.
- كل رقم مخرج يحمل وسم المصدر (`provenance_tags`).
- لا تعدّل `data/extracted/source_extracts.json` أو `config/fiscal_assumptions.json` دون طلب صريح.
- شغّل `python -m pytest -v` وحدّث `PROGRESS.md` قبل إنهاء أي مهمة.
