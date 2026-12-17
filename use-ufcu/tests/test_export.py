import argparse
import csv
from datetime import date
from io import StringIO
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ufcu


NAVIGATION = '<nav aria-label="Navigation bar"><button>Accounts</button></nav>'
ACCOUNT = '<main><a href="/en/my-accounts/details/example/transactions">BUSINESS CHECKING</a></main>'
TRANSACTIONS = """
<main>
  <button id="filters" onclick="document.querySelector('section').hidden = false">Filter</button>
  <section hidden>
    <label>Start Date<input id="start"></label>
    <label>End Date<input id="end"></label>
    <button id="apply">Apply</button>
  </section>
  <button aria-label="available export types" onclick="document.querySelector('#export').hidden = false">Download</button>
  <button id="export" hidden onclick="location.href = '/test-download'">SPREADSHEET</button>
</main>
<script>
  document.querySelector('#apply').onclick = () => {
    if (document.querySelector('#start').value === '01/01/2026' && document.querySelector('#end').value === '01/31/2026') {
      document.querySelector('#filters').textContent = 'Filters Applied (2)';
    }
  };
</script>
"""


def csv_data(number="5559876", day="01/16/2026"):
    result = StringIO()
    writer = csv.DictWriter(result, fieldnames=sorted(ufcu.REQUIRED_COLUMNS))
    writer.writeheader()
    writer.writerow({"Account number(BBAN)": number, "Account name": "BUSINESS CHECKING", "Book date": day,
                     "Currency": "USD", "Amount": "21.00", "Credit/debit indicator": "Credit",
                     "Transaction reference": "example", "Description": "Synthetic transaction"})
    return result.getvalue()


class ExportTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.args = argparse.Namespace(profile="example", account_name="BUSINESS CHECKING", account_last_four="9876",
                                       start=date(2026, 1, 1), end=date(2026, 1, 31), interactive=False,
                                       out=self.directory / "transactions.csv")

    def test_headless_export_saves_only_the_verified_attachment(self):
        def download_fixture(page, args, stage):
            def route(request):
                if request.request.url == ufcu.ACCOUNT_LIST:
                    request.fulfill(content_type="text/html", body=NAVIGATION + ACCOUNT)
                elif ufcu.TRANSACTIONS.fullmatch(request.request.url):
                    request.fulfill(content_type="text/html", body=NAVIGATION + TRANSACTIONS)
                elif request.request.url == f"{ufcu.PORTAL}/test-download":
                    request.fulfill(content_type="text/csv", headers={"Content-Disposition": "attachment; filename=transactions.csv"},
                                    body=csv_data())
                else:
                    request.abort()

            page.context.route("**/*", route)
            download_csv(page, args, stage)

        download_csv = ufcu.download_csv
        with patch.dict(os.environ, {"AGENT_HANDS_STATE_DIR": str(self.directory / "state")}):
            with patch.object(ufcu, "download_csv", side_effect=download_fixture):
                report = ufcu.export(self.args)
                self.assertEqual(report["rows"], 1)
                self.assertEqual(self.args.out.read_bytes(), csv_data().encode())
                self.assertEqual(self.args.out.stat().st_mode & 0o777, 0o600)
                with self.assertRaisesRegex(ufcu.ExportError, "Choose a new"):
                    ufcu.export(self.args)
        self.assertFalse(list(self.directory.glob(".ufcu-*")))

    def test_wrong_account_and_out_of_period_csv_fail_validation(self):
        self.args.out.write_text(csv_data(number="5559999"))
        with self.assertRaisesRegex(ufcu.ExportError, "selected UFCU account"):
            ufcu.verify_csv(self.args.out, self.args)
        self.args.out.write_text(csv_data(day="02/01/2026"))
        with self.assertRaisesRegex(ufcu.ExportError, "outside the requested date range"):
            ufcu.verify_csv(self.args.out, self.args)


if __name__ == "__main__":
    unittest.main()
