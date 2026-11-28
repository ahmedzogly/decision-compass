# سجل افتراضات الموازنة ومنهجية السيناريوهات

> **حُدّثت أرقام الأساس من التقارير المنشورة؛ ما زال `Placeholder` أي قيمة موسومة بذلك أو NEEDS_INPUT.** تُستبدل بالأرقام الفعلية من البيان المالي والتقرير المالي الشهري قبل أي عرض رسمي. النسخة البرمجية: `config/fiscal_assumptions.json`.

## 1. Editable Assumptions Registry

### 1.1 أرقام الأساس (محدّثة من التقارير المنشورة، يونيو–نوفمبر 2026)

| المعرّف | البند | القيمة | الوحدة | الحالة |
|---|---|---|---|---|
| `budget_brent_price` | برنت المقدر | 75 | USD/bbl | VERIFIED_PUBLIC_REPORTS |
| `fx_rate` | سعر الصرف المقدر | 47 (تحوط هيئة البترول 49 — غير مؤكد) | EGP/USD | VERIFIED / UNVERIFIED |
| `fuel_subsidy_budget` | دعم المواد البترولية 26/27 (مقابل 75.03 في 25/26) | 15.84 | مليار جنيه | VERIFIED (تقارير: 15.8–16.5) |
| `total_revenue_budget` | الإيرادات | 4,054 | مليار جنيه | USER_PROVIDED_UNVERIFIED |
| `total_expenditure_budget` | المصروفات | 5,100 | مليار جنيه | USER_PROVIDED_UNVERIFIED |
| `deficit_pct_gdp_target` | العجز الكلي المستهدف | 4.9% | % من الناتج | VERIFIED |
| `debt_to_gdp_target` | هدف الدين (يونيو 2027) | 78% | % من الناتج | VERIFIED |
| `gdp_nominal` | الناتج الاسمي 26/27 | 21,350 | مليار جنيه | DERIVED: (5,100−4,054)÷4.9% (الناتج 24/25 = 17,688 من الملف) |
| `interest_payments_proxy` | فوائد (بديل مؤقت = موازنة 25/26) | 2,298.0 | مليار جنيه | PROXY (موازنة 26/27 غير موجودة في الملف) |
| `total_public_debt` | دين أجهزة الموازنة يونيو 2025 (محلي 11,072.3 + خارجي 3,892.0) | 14,964.3 | مليار جنيه | VERIFIED_FROM_UPLOADED_FILE (تحت المراجعة) |
| `avg_debt_life_years` | متوسط عمر المحفظة | 2.92 | سنة | VERIFIED_FROM_UPLOADED_FILE |
| `variable_rate_debt_share` | نسبة الدين المتغير | — (بديل 0.5 في المعادلة) | نسبة | FALLBACK_ASSUMPTION (غير متاحة في الملفات الأربعة) |

**حُلّ تعارض الاتساق:** العجز = 5,100 − 4,054 = 1,046 = 4.9% من ناتج مقدّر 21,350 (وليس 18,750).

**اكتشاف مهم للمسار 2:** 87% من فوائد 2024/25 محلية (1,670.5 من 1,919.1 مليار) و12% فقط خارجية، ومتوسط عمر المحفظة 2.92 سنة. لذلك أثر الفائدة العالمية يمر أساساً عبر عوائد الخزانة المحلية (`domestic_rate_beta_to_global`)، وليس عبر الدين الخارجي وحده. عُدّلت الصيغة في `fiscal_assumptions.json`.

### 1.2 معاملات الحساسية — `editable_assumption: true`

| المعرّف | المعنى | القيمة | الحالة |
|---|---|---|---|
| `oil_subsidy_per_usd` | عبء الموازنة لكل +1$ فوق 75$ (مليار جنيه/سنة) | **4.0** | USER_PROVIDED_UNVERIFIED (المصدر مقتطع؛ الوحدة تحتاج تأكيد) |
| `pass_through_ratio` | نسبة التمرير للمستهلك | **0.0** | DESIGN_DEFAULT |
| `oil_pass_through_to_deficit` | انتقال الدعم للعجز | 1.0 | PLACEHOLDER |
| `oil_revenue_offset_per_usd` | عوائد معوِّضة لكل +1$ | 0.3 | PLACEHOLDER |
| `rate_pass_through_variable` | انتقال الفائدة للدين المتغير | 0.6 | PLACEHOLDER |
| `rate_pass_through_rollover` | أثر إعادة التمويل | 0.25 | PLACEHOLDER |

## 2. منهجية السيناريوهات

**المبدأ:** كل سيناريو = مجموعة قيم لمتغيرات الصدمة، تُقارن بـ Base Parameters، وتُحسب الفروق في Python فقط.

| المتغير | Upside (متفائل) | Baseline (أساسي) | Downside (متشائم) | المرجعية |
|---|---|---|---|---|
| Brent (USD/bbl) | 70 | 85 | 110 | نطاقات التوقع في IMF WEO / Pink Sheet — **يتحقق من الأرقام الحالية** |
| Fed Funds / SOFR (%) | 3.25 | 4.00 | 5.25 | مسار الفائدة في توقعات IMF / مسار السوق — **استرشادي** |
| سعر الصرف (EGP/USD) | 48 | 50 | 56 | افتراض قابل للتعديل |

**قواعد:**
1. قيم Baseline تُسحب من آخر توقع IMF/Pink Sheet عند التشغيل وتُوسم بتاريخ السحب؛ القيم الحالية placeholders.
2. Upside/Downside تمثّلان نطاق ±(1–1.5) انحراف معياري تاريخي تقريبي، يُحسب لاحقاً من سلسلة Pink Sheet.
3. يستطيع المستخدم تعديل أي قيمة فيُسجَّل التعديل في Audit Trail ويُعاد الحساب.

## 3. الصيغ (يطبقها المحرك الحسابي)

**المسار 1 — الطاقة:**
```
Δsubsidy   = (Brent_scn − budget_brent_price) × oil_subsidy_per_usd × (1 − pass_through_ratio)
Δrevenue   = (Brent_scn − budget_brent_price) × oil_revenue_offset_per_usd
Δdeficit   = Δsubsidy × oil_pass_through_to_deficit − Δrevenue
deficit_pct_gdp = (total_deficit_budget + Δdeficit) / gdp_nominal
```
**المسار 2 — الفائدة:**
```
Δrate_pp   = global_rate_pct − budget_reference_rate

# القناة الخارجية (variable_rate_debt_share = null ← يُستخدم البديل 0.5)
Δexternal  = debt_external × (variable_rate_debt_share ?? 0.5) × (Δrate_pp/100) × rate_pass_through_variable

# القناة المحلية (87% من الفوائد محلية)
Δdomestic  = debt_domestic × domestic_repricing_share × (Δrate_pp × domestic_rate_beta_to_global / 100)

Δinterest  = Δexternal + Δdomestic
interest_to_revenue = (interest_payments_proxy + Δinterest) / total_revenue_budget
```
> مطابقة حرفياً لـ `formulas.rate_path` في `config/fiscal_assumptions.json`. `interest_payments_proxy` (= موازنة 25/26) يحل محل `interest_payments_budget` لحين توفر موازنة 26/27.

## 4. ما أحتاجه لاستبدال الـ Placeholders
أرقام الموازنة المعتمدة والتقرير المالي الشهري الأخير (الدعم، الفوائد، الإيرادات، العجز)، وهيكل الدين (عملة/ثابت-متغير/آجال)، وبيانات الدعم الشهرية لمعايرة `oil_subsidy_per_usd`.


## 5. مقارنة تقديرات IMF (2026/27، قطاع الموازنة، % من الناتج)
| المؤشر | IMF 24/98 (أبريل 2024) | IMF 26/69 (فبراير 2026) | الفجوة |
|---|---|---|---|
| الفوائد | 9.7 | 11.8 | +2.1 |
| العجز الكلي | −4.1 | −7.0 | −2.9 |
| دعم الوقود | 1.0 | 0.3 | −0.7 |

المصدر: جدول 3b في التقريرين (ص34 و ص28 PDF). تعريفات IMF لقطاع الموازنة تختلف عن هدف الموازنة المعلن (4.9%)، وهذه فجوة معرفية يجب أن يعرضها النظام ولا يخفيها.
