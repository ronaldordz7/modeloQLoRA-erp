"""Regresiones de la política de proyección v1.1; no utilizan los SQL Gold."""
import copy
import json
import unittest
from pathlib import Path

from src.data.migrate_request_contract_v1_1 import (
    projection_from_defaults, read_jsonl, resolve_time_sources,
    resolve_special_dimension, migrate, schema_fields,
    schema_temporal_fields, TRAIN,
)

ROOT = Path(__file__).resolve().parents[1]
POLICIES = json.loads(
    (ROOT / "configs/request_contract_v1.1_policies_draft.json").read_text(encoding="utf-8")
)


class ProjectionPolicyTests(unittest.TestCase):
    def test_supply_identity_and_metrics(self):
        req = {
            "intent": "list", "dimensions": ["supply"], "group_by": [],
            "metrics": ["current_stock", "minimum_stock"],
        }
        fields = {"supply.id", "supply.name", "supply.unit_of_measure", "supply.current_stock"}
        got, errors = projection_from_defaults(req, fields, POLICIES)
        self.assertEqual(errors, [])
        self.assertEqual(got, [
            "supply.id", "supply.name", "supply.unit_of_measure", "current_stock", "minimum_stock"
        ])

    def test_missing_optional_description_is_not_invented(self):
        req = {
            "intent": "aggregate", "dimensions": ["supplier"], "group_by": ["supplier"],
            "metrics": ["purchase_invoiced_total"],
        }
        got, errors = projection_from_defaults(req, {"supplier.id"}, POLICIES)
        self.assertEqual(errors, [])
        self.assertEqual(got, ["supplier.id", "purchase_invoiced_total"])

    def test_scalar_dimension_ambiguous_blocks(self):
        req = {"intent": "list", "dimensions": ["voucher_type"], "group_by": [], "metrics": []}
        got, errors = projection_from_defaults(
            req, {"sales_invoice.voucher_type", "purchase_invoice.voucher_type"}, POLICIES
        )
        self.assertEqual(got, [])
        self.assertIn("scalar_dimension_not_unique:voucher_type:2", errors)

    def test_unknown_dimension_blocks(self):
        req = {"intent": "timeseries", "dimensions": ["unknown_day"], "group_by": ["unknown_day"], "metrics": ["sales_payments_total"]}
        got, errors = projection_from_defaults(req, {"sales_payment.paid_at"}, POLICIES)
        self.assertEqual(got, [])
        self.assertIn("dimension_policy_missing:unknown_day", errors)

    def test_scalar_comparison_returns_metrics(self):
        req = {"intent": "comparison", "dimensions": [], "group_by": [], "metrics": ["sales_invoice_count", "purchase_invoice_count"]}
        got, errors = projection_from_defaults(req, set(), POLICIES)
        self.assertEqual(errors, [])
        self.assertEqual(got, ["sales_invoice_count", "purchase_invoice_count"])

    def test_list_without_dimensions_is_not_guessed(self):
        req = {"intent": "list", "dimensions": [], "group_by": [], "metrics": ["current_stock"]}
        got, errors = projection_from_defaults(req, set(), POLICIES)
        self.assertEqual(got, [])
        self.assertEqual(errors, ["output_fields_require_authorized_projection"])

    def test_unapproved_principle_blocks(self):
        req = {"intent": "list", "dimensions": ["supply"], "group_by": [], "metrics": ["current_stock"]}
        not_approved = dict(POLICIES)
        not_approved["projection_principle"] = {"decision": "pending"}
        got, errors = projection_from_defaults(req, {"supply.id"}, not_approved)
        self.assertEqual(got, [])
        self.assertEqual(errors, ["projection_principle_not_approved"])


class TemporalPolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Solo lee train. Las consultas Gold y los splits congelados no se usan.
        cls.records = {r["id"]: r for r in read_jsonl(TRAIN)}

    def resolve(self, case_id, policies=None):
        record = self.records[case_id]
        return resolve_time_sources(record, record["request"], policies or POLICIES)

    def test_generic_date_candidates_are_exhaustive_but_unapproved(self):
        with_date = [r for r in self.records.values()
                     if isinstance(r["request"].get("time"), dict)
                     and r["request"]["time"].get("concept") == "date"]
        self.assertEqual(len(with_date), 34)
        self.assertEqual(sum(len(schema_temporal_fields(r["db_schema"])) == 1
                             for r in with_date), 23)
        self.assertEqual(sum(len(schema_temporal_fields(r["db_schema"])) > 1
                             for r in with_date), 11)
        for r in with_date:
            sources, blockers, review = self.resolve(r["id"])
            self.assertEqual(blockers, [], r["id"])
            self.assertTrue(sources, r["id"])
            self.assertTrue(review, r["id"])

    def test_invoice_payment_uses_invoice_population_not_payment_date(self):
        sources, blockers, _ = self.resolve("LB-GOLD-0061")
        self.assertEqual(blockers, [])
        self.assertEqual([x["field"] for x in sources], ["sales_invoice.issued_at"])

    def test_customer_payment_requires_two_date_sources(self):
        sources, blockers, _ = self.resolve("LB-GOLD-0108")
        self.assertEqual(blockers, [])
        self.assertEqual([x["field"] for x in sources],
                         ["sales_invoice.issued_at", "sales_payment.paid_at"])
        self.assertEqual([x["scope"] for x in sources],
                         ["entity_population", "linked_payment_period"])

    def test_purchases_invoice_count_has_independent_metric_dates(self):
        sources, blockers, _ = self.resolve("LB-GOLD-0104")
        self.assertEqual(blockers, [])
        self.assertEqual({x["metric"]: x["field"] for x in sources}, {
            "sales_invoice_count": "sales_invoice.issued_at",
            "purchase_invoice_count": "purchase_invoice.issued_at",
        })

    def test_supplier_payments_use_paid_at_not_invoice_issue_date(self):
        for case_id in ("LB-GOLD-0071", "LB-GOLD-0077"):
            sources, blockers, _ = self.resolve(case_id)
            self.assertEqual(blockers, [])
            self.assertEqual([x["field"] for x in sources], ["purchase_payment.paid_at"])

    def test_accounting_coverage_is_filtered_by_invoice_date(self):
        sources, blockers, _ = self.resolve("LB-GOLD-0110")
        self.assertEqual(blockers, [])
        self.assertEqual([x["field"] for x in sources], ["sales_invoice.issued_at"])

    def test_unavailable_temporal_field_blocks(self):
        altered = copy.deepcopy(POLICIES)
        altered["time_profiles_by_subject"]["supplier_payments"]["sources"][0]["field"] = "purchase_invoice.missing"
        sources, blockers, _ = self.resolve("LB-GOLD-0071", altered)
        self.assertEqual(sources, [])
        self.assertIn("time_profile_field_missing_or_not_temporal", blockers)

    def test_required_conditions_cannot_be_omitted(self):
        altered = copy.deepcopy(POLICIES)
        altered["time_profiles_by_subject"]["customer_billing_payments"]["required_conditions"] = ["invented_condition"]
        sources, blockers, _ = self.resolve("LB-GOLD-0108", altered)
        self.assertEqual(sources, [])
        self.assertIn("time_profile_required_conditions_missing", blockers)


class SpecialDimensionTests(unittest.TestCase):
    """Solo train/request/schema/evidence. No se inspecciona SQL Gold."""

    @classmethod
    def setUpClass(cls):
        cls.records = {r["id"]: r for r in read_jsonl(TRAIN)}

    def test_six_cases_produce_explicit_projection(self):
        cases = {
            "LB-GOLD-0032": ["supply.type", "supply_count"],
            "LB-GOLD-0063": ["payment_day", "sales_payments_total"],
            "LB-GOLD-0092": ["journal_entry_date", "total_debit", "total_credit"],
            "LB-GOLD-0097": ["child_account.id", "child_account.code", "child_account.name",
                              "parent_account.id", "parent_account.code", "parent_account.name"],
            "LB-GOLD-0099": ["source_type", "journal_entry_count"],
            "LB-GOLD-0114": ["accounting_status", "sales_invoice_count"],
        }
        for case_id, expected in cases.items():
            record = self.records[case_id]
            with self.subTest(case_id=case_id):
                got, errors = projection_from_defaults(
                    record["request"], schema_fields(record["db_schema"]), POLICIES
                )
                self.assertEqual(errors, [])
                self.assertEqual(got, expected)

    def test_special_dimensions_have_semantics_and_stay_unapproved(self):
        from src.data.migrate_request_contract_v1_1 import load_json, METRICS, CONDITIONS
        metrics = {m["id"]: m for m in load_json(METRICS)}
        conditions = load_json(CONDITIONS)
        for case_id in ("LB-GOLD-0032", "LB-GOLD-0063", "LB-GOLD-0092",
                        "LB-GOLD-0097", "LB-GOLD-0099", "LB-GOLD-0114"):
            with self.subTest(case_id=case_id):
                converted, errors, reviews = migrate(self.records[case_id], metrics, conditions, POLICIES)
                self.assertEqual(errors, [])
                self.assertTrue(converted["request"]["dimension_semantics"])
                self.assertTrue(any("special_dimension_pending_business_approval" in x for x in reviews))

    def test_special_dimension_wrong_subject_blocks(self):
        req = copy.deepcopy(self.records["LB-GOLD-0063"]["request"])
        req["subject"] = "purchase_payment"
        _, _, blockers = resolve_special_dimension(
            "payment_day", req, schema_fields(self.records["LB-GOLD-0063"]["db_schema"]), POLICIES
        )
        self.assertIn("special_dimension_subject_mismatch:payment_day", blockers)

    def test_special_dimension_wrong_grain_blocks(self):
        req = copy.deepcopy(self.records["LB-GOLD-0063"]["request"])
        req["time"]["grain"] = "month"
        _, _, blockers = resolve_special_dimension(
            "payment_day", req, schema_fields(self.records["LB-GOLD-0063"]["db_schema"]), POLICIES
        )
        self.assertIn("special_dimension_time_mismatch:payment_day", blockers)

    def test_special_dimension_missing_source_blocks(self):
        req = self.records["LB-GOLD-0114"]["request"]
        _, _, blockers = resolve_special_dimension(
            "accounting_status", req, {"sales_invoice.id"}, POLICIES
        )
        self.assertTrue(any(x.startswith("special_dimension_source_missing:accounting_status:") for x in blockers))

    def test_virtual_aliases_not_permitted_without_profile(self):
        altered = copy.deepcopy(POLICIES)
        del altered["projection_defaults"]["special_dimensions"]["child_account"]
        record = self.records["LB-GOLD-0097"]
        got, errors = projection_from_defaults(record["request"], schema_fields(record["db_schema"]), altered)
        self.assertEqual(got, [])
        self.assertIn("dimension_policy_missing:child_account", errors)


if __name__ == "__main__":
    unittest.main()
