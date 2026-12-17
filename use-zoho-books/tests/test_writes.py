"""Check the write approval boundary without contacting Zoho."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import zoho_books
import zoho_books_writes as writes
from zoho_books_api import ZohoError


def journal():
    return {
        "journal_date": "2026-01-15",
        "reference_number": "fixture-1",
        "line_items": [
            {"account_id": "100", "amount": 12.50, "debit_or_credit": "debit"},
            {"account_id": "200", "amount": 12.50, "debit_or_credit": "credit"},
        ],
    }


class WriteTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / "journal.json"
        self.source.write_text(json.dumps(journal()))
        self.profile = {"organization_id": "125", "region": "us", "bookkeeping": True}
        self.args = SimpleNamespace(
            command="create-journal", alias="ZOHO_BOOKS_TEST_OAUTH",
            from_file=self.source, execute=False, expect=None,
        )

    def fetch(self, profile, token, path, **kwargs):
        if path == "/journals":
            self.assertEqual(kwargs["reference_number"], "fixture-1")
            return {"journals": []}
        self.assertEqual(path, "/journals/900")
        return {"journal": {"journal_id": "900", "reference_number": "fixture-1"}}

    def test_preview_and_exact_execution_verify_and_block_replay(self):
        response = {"code": 0, "journal": {"journal_id": "900"}}
        with patch.object(writes, "read_books", side_effect=self.fetch), \
             patch.object(writes, "request_json", return_value=response) as send, \
             patch.dict(os.environ, {"AGENT_HANDS_STATE_DIR": str(self.root)}):
            preview = writes.run_write(self.args, self.profile, "test-token")
            send.assert_not_called()
            self.args.execute = True
            self.args.expect = "0" * 64
            with self.assertRaisesRegex(ZohoError, "approved preview"):
                writes.run_write(self.args, self.profile, "test-token")
            send.assert_not_called()
            self.args.expect = preview["fingerprint"]
            result = writes.run_write(self.args, self.profile, "test-token")
            self.assertEqual(result["verification"], "verified")
            self.assertEqual(send.call_args.kwargs["method"], "POST")
            self.assertEqual(send.call_args.kwargs["body"], journal())
            with self.assertRaisesRegex(ZohoError, "already attempted"):
                writes.run_write(self.args, self.profile, "test-token")
            self.assertEqual(send.call_count, 1)

    def test_ambiguous_response_records_attempt_and_blocks_replay(self):
        with patch.object(writes, "read_books", side_effect=self.fetch), \
             patch.object(writes, "request_json", side_effect=ZohoError("timeout")) as send, \
             patch.dict(os.environ, {"AGENT_HANDS_STATE_DIR": str(self.root)}):
            preview = writes.run_write(self.args, self.profile, "test-token")
            self.args.execute = True
            self.args.expect = preview["fingerprint"]
            with self.assertRaisesRegex(ZohoError, "outcome uncertain"):
                writes.run_write(self.args, self.profile, "test-token")
            with self.assertRaisesRegex(ZohoError, "already attempted"):
                writes.run_write(self.args, self.profile, "test-token")
            self.assertEqual(send.call_count, 1)

    def test_unbalanced_journal_stops_before_read(self):
        draft = journal()
        draft["line_items"][1]["amount"] = 13
        self.source.write_text(json.dumps(draft))
        with patch.object(writes, "read_books") as read:
            with self.assertRaisesRegex(ZohoError, "must balance"):
                writes.run_write(self.args, self.profile, "test-token")
            read.assert_not_called()

    def test_statement_overlap_uses_real_last_import_date_field(self):
        args = SimpleNamespace(command="import-statement", account_id="100")
        read = Mock(side_effect=[
            {"bankaccount": {"account_id": "100"}},
            {"statement": {"from_date": "2026-01-01", "to_date": "2026-01-31"}},
        ])
        with self.assertRaisesRegex(ZohoError, "overlaps"):
            writes.preflight(args, {"start_date": "2026-01-30"}, read)

    def test_payload_targets_for_bank_commands(self):
        args = SimpleNamespace(account_id="100", transaction_id="300", reconciliation_id="290",
                               statement_date="2026-01-10")
        match = {"transactions_to_be_matched": [{"transaction_id": "400", "transaction_type": "transfer_fund"}]}
        args.command = "match"
        self.assertEqual(writes.transaction_write(args, match)[:2],
                         ("POST", "/banktransactions/uncategorized/300/match"))
        args.command = "categorize"
        category = {"from_account_id": "200", "to_account_id": "100", "transaction_type": "interest_income",
                    "amount": 20, "date": "2026-01-10"}
        self.assertEqual(writes.transaction_write(args, category)[1], "/banktransactions/uncategorized/300/categorize")
        args.command = "categorize-expense"
        expense = {"account_id": "200", "amount": 20, "date": "2026-01-10"}
        self.assertEqual(writes.transaction_write(args, expense)[2]["paid_through_account_id"], "100")
        rec = {"start_date": "2026-01-01", "end_date": "2026-01-31", "closing_balance": 20,
               "transactions_to_be_reconciled": [{"transaction_id": "400"}]}
        args.command = "create-reconciliation"
        self.assertEqual(writes.reconciliation(args, rec)[:2], ("POST", "/bankaccounts/100/reconciliations"))
        args.command = "update-reconciliation"
        self.assertEqual(writes.reconciliation(args, rec)[:2], ("PUT", "/bankaccounts/100/reconciliations/290"))
        statement = {"start_date": "2026-01-01", "end_date": "2026-01-31",
                     "transactions": [{"transaction_id": "fixture-row-1", "date": "2026-01-10",
                                       "amount": 20, "debit_or_credit": "credit"}]}
        self.assertEqual(writes.import_statement(statement, "100")[:2], ("POST", "/bankstatements"))


if __name__ == "__main__":
    unittest.main()
