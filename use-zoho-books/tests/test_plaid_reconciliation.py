import argparse
from datetime import date
from pathlib import Path
import sys
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "setup-zoho-books/scripts"), str(ROOT / "use-zoho-books/scripts")]

from plaid_reconciliation import reconcile_plaid
from plaid_read import items
from zoho_books_api import ZohoError


class PlaidReconciliationTest(unittest.TestCase):
    def setUp(self):
        self.args = argparse.Namespace(account_id="123", account_last_four="1234", plaid_item="example-item",
                                       plaid_account="example-checking", start=date(2026, 1, 1), end=date(2026, 1, 31),
                                       opening_balance="100.00", closing_balance="110.00")
        self.ledger = [{"transaction_id": "19", "account_id": "123", "currency_code": "USD",
                        "date": "2026-01-02", "amount": "15.00", "debit_or_credit": "debit",
                        "reference_number": "bank-reference"}]
        self.pages = [
            [self.transaction("example-pending", "2026-01-01", "4.00", pending=True),
             self.transaction("example-foreign", "2026-01-02", "30.00", account_id="example-savings")],
            [self.transaction("example-credit", "2026-01-02", "-15.00"),
             self.transaction("example-debit", "2026-01-03", "5.00")],
        ]

    def transaction(self, ident, day, amount, account_id="example-checking", pending=False):
        return {"transaction_id": ident, "account_id": account_id, "date": day, "amount": amount,
                "iso_currency_code": "USD", "pending": pending, "name": "Synthetic transaction"}

    def read_zoho(self, endpoint, **query):
        if endpoint == "/bankaccounts/123":
            return {"bankaccount": {"account_id": "123", "account_type": "bank", "currency_code": "USD",
                                    "bank_account_number": "XXXX1234"}}
        self.assertEqual(endpoint, "/banktransactions")
        self.assertEqual(query["account_id"], "123")
        return {"banktransactions": self.ledger, "page_context": {"has_more_page": False}}

    def read_plaid(self, *command):
        item = {"item_id": "example-item"}
        if command[:2] == ("item", "get"):
            return {"item": item, "accounts": [{"account_id": "example-checking", "name": "Checking", "type": "depository",
                                                 "mask": "1234", "balances": {"iso_currency_code": "USD"}}]}
        self.assertEqual(command[:2], ("transactions", "list"))
        offset = int(command[command.index("--offset") + 1])
        return {"item": item, "transactions": self.pages[offset // 2], "total_transactions": 4}

    @patch("plaid_read.PAGE_SIZE", 2)
    def test_compares_all_pages_for_the_selected_account_and_keeps_existing_reference(self):
        report = reconcile_plaid(self.args, self.read_zoho, self.read_plaid)
        self.assertEqual(report["pending_skipped"], 1)
        self.assertEqual(report["bank_net"], "10.00")
        self.assertEqual(report["statement_balance_difference"], "0.00")
        self.assertEqual(len(report["likely_matches"]), 1)
        [candidate] = report["import_preview"]["transactions"]
        self.assertEqual(candidate["amount"], 5)
        self.assertEqual(candidate["debit_or_credit"], "credit")
        self.assertTrue(candidate["transaction_id"].startswith("plaid-"))

    @patch("plaid_read.PAGE_SIZE", 2)
    def test_incomplete_pages_fail_before_generating_a_preview(self):
        self.pages[1].pop()
        with self.assertRaisesRegex(ZohoError, "incomplete or changing"):
            reconcile_plaid(self.args, self.read_zoho, self.read_plaid)

    def test_item_listing_excludes_access_token(self):
        actual = items(lambda *args: {"items": [{"item_id": "example-item", "institution_id": "example-institution",
                                                 "access_token": "synthetic-sensitive-value"}]})
        self.assertEqual(actual, [{"item_id": "example-item", "institution_id": "example-institution"}])


if __name__ == "__main__":
    unittest.main()
