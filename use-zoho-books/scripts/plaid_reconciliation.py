"""Adapt posted Plaid transactions to the Zoho Books comparison."""

from pathlib import Path
import sys

from bank_reconciliation import Transaction, comparison_balances, money, reconcile_bank
from zoho_books_api import ZohoError, numeric_id

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "use-plaid" / "scripts"))
from plaid_read import add_selection, iso_day, posted_transactions
from plaid_runtime import PlaidError, add_credentials, plaid_reader


def register_plaid(commands):
    compare = commands.add_parser("reconcile-plaid", help="Compare posted Plaid activity to a Zoho bank register")
    compare.add_argument("account_id", type=numeric_id)
    compare.add_argument("--opening-balance")
    compare.add_argument("--closing-balance")
    add_selection(compare)
    add_credentials(compare)


def reconcile_plaid(args, read, read_plaid=None):
    balances = comparison_balances(args)
    try:
        result = posted_transactions(plaid_reader(args) if read_plaid is None else read_plaid,
                                     args.plaid_item, args.plaid_account, args.account_last_four, args.start, args.end)
    except PlaidError as error:
        raise ZohoError(f"Plaid: {error}") from None
    if result["account_type"] != "depository" or result["currency"] != "USD":
        raise ZohoError("Plaid did not confirm a USD depository account.")
    bank = []
    for row in result["transactions"]:
        try:
            amount = money(row["amount"])
        except ValueError:
            raise ZohoError("Plaid returned an unsupported transaction amount.") from None
        if row["currency"] != "USD" or amount == 0:
            raise ZohoError("Plaid returned a non-USD or zero posted transaction.")
        # Plaid's ID is suitable for stable import IDs but is not a bank reference shared with Zoho.
        bank.append(Transaction(row["id"], iso_day(row["date"]), amount, "", description=row["description"]))
    report = reconcile_bank(args, read, bank, balances, source="plaid")
    report.update(plaid_account_id=result["account_id"], plaid_account_name=result["account_name"],
                  pending_skipped=result["pending_skipped"])
    return report
