from datetime import date
from pathlib import Path
import sys
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from plaid_read import PlaidError, items, posted_transactions


class PlaidReadTest(unittest.TestCase):
    def test_item_listing_excludes_access_tokens(self):
        result = items(lambda *args: {"items": [{"item_id": "example-item", "institution_id": "example-institution",
                                                 "access_token": "synthetic-sensitive-value"}]})
        self.assertEqual(result, [{"item_id": "example-item", "institution_id": "example-institution"}])

    @patch("plaid_read.PAGE_SIZE", 2)
    def test_reads_all_pages_and_returns_only_selected_posted_activity(self):
        item = {"item_id": "example-item"}
        account = {"account_id": "example-checking", "mask": "1234", "type": "depository",
                   "balances": {"iso_currency_code": "USD"}}
        posted = {"transaction_id": "posted", "account_id": "example-checking", "pending": False,
                  "date": "2026-01-02", "amount": "-15.00", "iso_currency_code": "USD"}
        pages = [[{**posted, "transaction_id": "other", "account_id": "example-savings"},
                  {**posted, "transaction_id": "pending", "pending": True}], [posted]]

        def read(*args):
            if args[:2] == ("item", "get"):
                return {"item": item, "accounts": [account]}
            return {"item": item, "transactions": pages[int(args[-1]) // 2], "total_transactions": 3}

        selection = (read, "example-item", "example-checking", "1234", date(2026, 1, 1), date(2026, 1, 31))
        result = posted_transactions(*selection)
        self.assertEqual(result["pending_skipped"], 1)
        self.assertEqual([(row["id"], row["amount"]) for row in result["transactions"]], [("posted", "15.00")])
        pages[1].clear()
        with self.assertRaisesRegex(PlaidError, "incomplete or changing"):
            posted_transactions(*selection)


if __name__ == "__main__":
    unittest.main()
