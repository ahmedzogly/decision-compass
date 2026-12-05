"""Read-only access to the final, explicitly approved fiscal observations."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any, Literal

from engine.fiscal_store import DEFAULT_DB_PATH, FiscalStore

Consumer = Literal["temporal_comparator", "fiscal_engine"]


def _spec(
    label_ar: str,
    expected_unit: str,
    sign_convention: str = "neutral",
    allowed_consumers: tuple[str, ...] = (),
    fiscal_engine_field: str | None = None,
) -> dict[str, Any]:
    return {
        "label_ar": label_ar,
        "expected_unit": expected_unit,
        "sign_convention": sign_convention,
        "allowed_consumers": list(allowed_consumers),
        "fiscal_engine_field": fiscal_engine_field,
    }


CANONICAL_METRIC_REGISTRY: dict[str, dict[str, Any]] = {
    # TemporalComparator indicators from source_extracts.json.
    "fuel_subsidy_pct_gdp": _spec(
        "دعم الوقود كنسبة من الناتج", "percent_of_GDP", "higher_is_worse",
        ("temporal_comparator",),
    ),
    "interest_pct_gdp": _spec(
        "الفوائد كنسبة من الناتج", "percent_of_GDP", "higher_is_worse",
        ("temporal_comparator",),
    ),
    "overall_balance_pct_gdp": _spec(
        "الرصيد الكلي كنسبة من الناتج", "percent_of_GDP", "higher_is_better",
        ("temporal_comparator",),
    ),
    # FiscalEngine inputs. Values are accepted only in the engine's declared unit.
    "budget_brent_price": _spec(
        "سعر برنت المقدر في الموازنة", "USD/bbl", "higher_is_worse",
        ("fiscal_engine",), "budget_brent_price",
    ),
    "oil_subsidy_per_usd": _spec(
        "حساسية دعم النفط لكل دولار", "EGP_bn per +1 USD/bbl per year",
        "higher_is_worse", ("fiscal_engine",), "oil_subsidy_per_usd",
    ),
    "pass_through_ratio": _spec(
        "نسبة تمرير تغير التكلفة للمستهلك",
        "ratio (0=الدولة تتحمل الفارق كاملاً، 1=تمرير كامل للمستهلك)",
        "higher_is_better",
        ("fiscal_engine",), "pass_through_ratio",
    ),
    "oil_revenue_offset_per_usd": _spec(
        "تعويض إيرادات النفط لكل دولار", "EGP_bn per USD/bbl", "higher_is_better",
        ("fiscal_engine",), "oil_revenue_offset_per_usd",
    ),
    "oil_pass_through_to_deficit": _spec(
        "انتقال دعم النفط إلى العجز", "coefficient", "higher_is_worse",
        ("fiscal_engine",), "oil_pass_through_to_deficit",
    ),
    "deficit_pct_gdp_target": _spec(
        "العجز الكلي المستهدف", "percent_of_GDP", "higher_is_worse",
        ("fiscal_engine",), "deficit_pct_gdp_target",
    ),
    "gdp_nominal": _spec(
        "الناتج المحلي الاسمي", "EGP_bn", "neutral", ("fiscal_engine",), "gdp_nominal",
    ),
    "budget_reference_rate": _spec(
        "الفائدة العالمية المرجعية", "percent", "higher_is_worse",
        ("fiscal_engine",), "budget_reference_rate",
    ),
    "debt_external": _spec(
        "الدين الخارجي", "EGP_bn", "higher_is_worse",
        ("fiscal_engine",), "debt_external",
    ),
    "debt_domestic": _spec(
        "الدين المحلي", "EGP_bn", "higher_is_worse",
        ("fiscal_engine",), "debt_domestic",
    ),
    "variable_rate_debt_share": _spec(
        "حصة الدين ذي الفائدة المتغيرة", "ratio", "higher_is_worse",
        ("fiscal_engine",), "variable_rate_debt_share",
    ),
    "rate_pass_through_variable": _spec(
        "انتقال الفائدة للدين المتغير", "coefficient", "higher_is_worse",
        ("fiscal_engine",), "rate_pass_through_variable",
    ),
    "domestic_repricing_share": _spec(
        "حصة الدين المحلي المعاد تسعيره سنوياً",
        "share of domestic debt repriced per year", "higher_is_worse",
        ("fiscal_engine",), "domestic_repricing_share",
    ),
    "domestic_rate_beta_to_global": _spec(
        "انتقال الفائدة العالمية للسوق المحلي", "coefficient", "higher_is_worse",
        ("fiscal_engine",), "domestic_rate_beta_to_global",
    ),
    "interest_payments_proxy": _spec(
        "مدفوعات الفوائد (بديل مؤقت)", "EGP_bn", "higher_is_worse",
        ("fiscal_engine",), "interest_payments_proxy",
    ),
    "total_revenue_budget": _spec(
        "إجمالي الإيرادات العامة", "EGP_bn", "higher_is_better",
        ("fiscal_engine",), "total_revenue_budget",
    ),
    # Upload-sample metric IDs are registered for storage and review, but are
    # intentionally not adapted to either engine without an explicit mapping.
    "REV-DOM": _spec("الإيرادات المحلية", "EGP million"),
    "REV-EXT": _spec("الإيرادات الخارجية", "EGP million"),
    "REV-TOTAL": _spec("إجمالي الإيرادات", "EGP million"),
    "GS005-BILATERAL": _spec("قروض ثنائية", "USD million", "higher_is_worse"),
    "GS005-INTL-ORGS": _spec("منظمات دولية", "USD million", "higher_is_worse"),
    "GS005-BONDS": _spec("سندات", "USD million", "higher_is_worse"),
    "GS005-PARIS-CLUB": _spec("نادي باريس", "USD million", "higher_is_worse"),
    "GS005-TOTAL": _spec("إجمالي الدين الخارجي", "USD million", "higher_is_worse"),
}


class ApprovedDataError(ValueError):
    """Validation error with a stable machine-readable code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class ApprovedDataRepository:
    """Query approved observations only; pending ingestion data is invisible."""

    def __init__(
        self,
        db_path: Path | str | None = None,
        *,
        store: FiscalStore | None = None,
    ) -> None:
        if store is not None and db_path is not None:
            raise ValueError("Pass either db_path or store, not both.")
        self.store = store or FiscalStore(
            db_path or DEFAULT_DB_PATH,
            initialize=False,
        )

    @staticmethod
    def validate_metric(
        metric_id: str,
        unit: str,
        consumer: Consumer,
    ) -> dict[str, Any]:
        spec = CANONICAL_METRIC_REGISTRY.get(metric_id)
        if spec is None:
            raise ApprovedDataError(
                "UNSUPPORTED_METRIC_ID",
                f"Metric '{metric_id}' is not in CANONICAL_METRIC_REGISTRY.",
            )
        if unit != spec["expected_unit"]:
            raise ApprovedDataError(
                "UNIT_MISMATCH",
                f"Metric '{metric_id}' expects unit '{spec['expected_unit']}', got '{unit}'.",
            )
        if consumer not in spec["allowed_consumers"]:
            raise ApprovedDataError(
                "METRIC_CONSUMER_NOT_ALLOWED",
                f"Metric '{metric_id}' is not approved for consumer '{consumer}'.",
            )
        return spec

    def list_observations(
        self,
        *,
        metric_ids: Iterable[str] | None = None,
        vintage_id: str | None = None,
        ref_period: str | None = None,
        accounting_basis: str | None = None,
        unit: str | None = None,
        consumer: Consumer | None = None,
    ) -> list[dict[str, Any]]:
        requested_metrics = tuple(dict.fromkeys(metric_ids or ()))
        if consumer is not None:
            if not requested_metrics:
                raise ValueError("metric_ids are required when validating a consumer binding.")
            for metric_id in requested_metrics:
                spec = CANONICAL_METRIC_REGISTRY.get(metric_id)
                if spec is None:
                    raise ApprovedDataError(
                        "UNSUPPORTED_METRIC_ID",
                        f"Metric '{metric_id}' is not in CANONICAL_METRIC_REGISTRY.",
                    )
                self.validate_metric(metric_id, unit or spec["expected_unit"], consumer)

        clauses = ["status = 'APPROVED'"]
        parameters: list[str] = []
        if requested_metrics:
            clauses.append("metric_id IN (" + ",".join("?" for _ in requested_metrics) + ")")
            parameters.extend(requested_metrics)
        if vintage_id is not None:
            clauses.append("vintage_id = ?")
            parameters.append(vintage_id)
        if ref_period is not None:
            clauses.append("ref_period = ?")
            parameters.append(ref_period)
        if accounting_basis is not None:
            clauses.append("accounting_basis = ?")
            parameters.append(accounting_basis)
        if unit is not None:
            clauses.append("unit = ?")
            parameters.append(unit)

        sql = f"""
            SELECT * FROM (
                SELECT approved_observations.*,
                    ROW_NUMBER() OVER (
                        PARTITION BY metric_id, ref_period, vintage_id, accounting_basis, unit
                        ORDER BY approved_at DESC, id DESC
                    ) AS version_rank
                FROM approved_observations
                WHERE {' AND '.join(clauses)}
            )
            WHERE version_rank = 1
            ORDER BY metric_id, ref_period, vintage_id, accounting_basis, unit
        """
        with self.store.read_connection() as connection:
            rows = connection.execute(sql, parameters).fetchall()

        records = [self._public_record(row) for row in rows]
        if consumer is not None:
            for record in records:
                self.validate_metric(record["metric_id"], record["unit"], consumer)
        bases = {record["accounting_basis"] for record in records}
        if len(bases) > 1:
            raise ApprovedDataError(
                "ACCOUNTING_BASIS_MISMATCH",
                "Approved observations from different accounting bases cannot be merged.",
            )
        return records

    def bind_for_consumer(
        self,
        metric_ids: Iterable[str],
        *,
        consumer: Consumer,
        vintage_id: str | None = None,
        ref_period: str | None = None,
        accounting_basis: str | None = None,
    ) -> list[dict[str, Any]]:
        return self.list_observations(
            metric_ids=metric_ids,
            vintage_id=vintage_id,
            ref_period=ref_period,
            accounting_basis=accounting_basis,
            consumer=consumer,
        )

    def fiscal_engine_overrides(
        self,
        metric_ids: Iterable[str],
        *,
        vintage_id: str | None = None,
        ref_period: str | None = None,
        accounting_basis: str | None = None,
    ) -> dict[str, str]:
        records = self.bind_for_consumer(
            metric_ids,
            consumer="fiscal_engine",
            vintage_id=vintage_id,
            ref_period=ref_period,
            accounting_basis=accounting_basis,
        )
        overrides: dict[str, str] = {}
        for record in records:
            spec = CANONICAL_METRIC_REGISTRY[record["metric_id"]]
            field = spec["fiscal_engine_field"]
            if field is None:
                raise ApprovedDataError(
                    "METRIC_CONSUMER_NOT_ALLOWED",
                    f"Metric '{record['metric_id']}' has no FiscalEngine field mapping.",
                )
            if field in overrides:
                raise ApprovedDataError(
                    "AMBIGUOUS_APPROVED_VALUE",
                    f"Multiple approved periods map to FiscalEngine field '{field}'; select one ref_period.",
                )
            overrides[field] = record["value"]
        return overrides

    @staticmethod
    def _public_record(row: Any) -> dict[str, Any]:
        record = dict(row)
        record.pop("version_rank", None)
        record["value"] = record.pop("value_decimal")
        record["domestic_value"] = record.pop("domestic_value_decimal")
        record["external_value"] = record.pop("external_value_decimal")
        return record
