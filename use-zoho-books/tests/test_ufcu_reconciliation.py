import argparse
import csv
from datetime import date
from pathlib import Path
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "setup-zoho-books/scripts"), str(ROOT / "use-zoho-books/scripts")]

from ufcu_reconciliation import FIELDS, reconcile_ufcu
from zoho_books_api import ZohoError


class UfcuReconciliationTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.args = argparse.Namespace(
            account_id="123", account_last_four="9876", csv=Path(temporary.name) / "transactions.csv",
            start=date(2026, 1, 1), end=date(2026, 1, 31), opening_balance="100.00", closing_balance="110.00",
        )

    def write_csv(self, *entries):
        with self.args.csv.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=sorted(FIELDS))
            writer.writeheader()
            for day, amount, direction, reference in entries:
                writer.writerow({"Account number(BBAN)": "5559876", "Account name": "Business checking",
                                 "Book date": day, "Amount": amount, "Currency": "USD",
                                 "Credit/debit indicator": direction, "Transaction reference": reference,
                                 "Description": "Synthetic transaction"})

    def book_row(self, day, amount, direction, identifier="90", reference=""):
        return {"transaction_id": identifier, "account_id": "123", "currency_code": "USD",
                "date": day, "amount": amount, "debit_or_credit": direction, "reference_number": reference}

    def compare(self, *pages):
        reads = []

        def read(path, **kwargs):
            if path == "/bankaccounts/123":
                return {"bankaccount": {"account_id": "123", "account_type": "bank", "currency_code": "USD",
                                        "bank_account_number": "XXXX9876"}}
            self.assertEqual(path, "/banktransactions")
            self.assertEqual(kwargs["account_id"], "123")
            reads.append(kwargs["page"])
            return {"banktransactions": pages[kwargs["page"] - 1],
                    "page_context": {"has_more_page": kwargs["page"] < len(pages)}}

        result = reconcile_ufcu(self.args, read)
        self.assertEqual(reads, list(range(1, len(pages) + 1)))
        return result

    def test_deposits_and_withdrawals_match_across_register_pages(self):
        self.write_csv(("01/02/2026", "15.00", "Credit", ""), ("01/03/2026", "-5.00", "Debit", ""))
        report = self.compare([self.book_row("2026-01-02", "15.00", "debit")],
                              [self.book_row("2026-01-03", "5.00", "credit", "91")])
        self.assertEqual(report["statement_balance_difference"], "0.00")
        self.assertEqual(report["bank_minus_zoho"], "0.00")
        self.assertEqual(len(report["likely_matches"]), 2)
        self.assertIsNone(report["import_preview"])

    def test_preview_contains_only_missing_rows_with_stable_ids_and_zoho_directions(self):
        self.write_csv(("01/02/2026", "15.00", "Credit", ""), ("01/03/2026", "5.00", "Debit", "ref-2"))
        rows = self.compare([])["import_preview"]["transactions"]
        self.assertEqual([(row["amount"], row["debit_or_credit"]) for row in rows], [(15, "debit"), (5, "credit")])
        book = [self.book_row("2026-01-02", "15.00", "debit")]
        retried = self.compare(book)["import_preview"]["transactions"]
        self.assertEqual(retried, rows[1:])

    def test_ambiguous_export_and_nearby_ledger_matches_require_review(self):
        self.args.closing_balance = "120.00"
        self.write_csv(("01/02/2026", "5.00", "Credit", ""), ("01/02/2026", "5.00", "Credit", ""),
                       ("01/08/2026", "10.00", "Credit", ""))
        report = self.compare([self.book_row("2026-01-09", "10.00", "debit")])
        self.assertEqual([row["possible_duplicate_in_export"] for row in report["needs_review"]], [True, True, False])
        self.assertFalse(report["bank_only"])
        self.assertIsNone(report["import_preview"])

    def test_wrong_account_is_rejected_and_balance_difference_suppresses_preview(self):
        self.write_csv(("01/02/2026", "8.00", "Credit", ""))
        report = self.compare([])
        self.assertEqual(report["statement_balance_difference"], "-2.00")
        self.assertIsNone(report["import_preview"])
        self.args.account_last_four = "9875"
        with self.assertRaisesRegex(ZohoError, "expected UFCU account"):
            self.compare([])


if __name__ == "__main__":
    unittest.main()
