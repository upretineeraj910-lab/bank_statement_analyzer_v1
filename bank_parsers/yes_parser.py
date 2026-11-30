"""Dedicated parser for YES Bank retail text-based e-statements (PyMuPDF)."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Callable, Optional

import fitz

_DATE_RE = re.compile(r"^\d{2}-[A-Za-z]{3}-\d{4}$")
_AMOUNT_RE = re.compile(r"^\d[\d,]*\.\d{2}$")
_HEADER_WORDS = {
    "Transaction", "Date", "Value", "Cheque", "Reference",
    "Description", "Withdrawals", "Deposits", "Running", "Balance",
}


def _date_iso(value: str) -> str:
    try:
        return datetime.strptime(value.title(), "%d-%b-%Y").date().isoformat()
    except ValueError:
        return ""


def _default_category(narration: str, debit: float, credit: float) -> str:
    text = narration.upper()
    if any(x in text for x in ("ACH DR", "TATACAPITAL", "EMI", "LOAN", "NACH")):
        return "EMI_LOAN"
    if "NEFT CR" in text and credit >= 10000:
        return "SALARY"
    if any(x in text for x in ("@MBK", "MOBIKWIK", "CRED", "PAYTM")):
        return "CC_WALLET_CHURN"
    return "GENERAL"


def parse_yes_pdf(
    pdf_source,
    password: Optional[str] = None,
    categorize_fn: Optional[Callable] = None,
    date_parser: Optional[Callable] = None,
):
    metadata = {
        "bank": "YES Bank",
        "borrower_name": "YES Bank Account Holder",
        "account_no": "",
        "branch": "YES Bank Branch",
        "sol_id": "",
        "ifsc": "",
        "cust_id": "",
        "email": "",
        "mobile": "",
        "account_type": "Savings Account",
        "period": "",
        "opening_balance": 0.0,
        "closing_balance": 0.0,
        "total_withdrawals": 0.0,
        "total_deposits": 0.0,
    }
    records = []
    doc = None
    try:
        if isinstance(pdf_source, (bytes, bytearray)):
            doc = fitz.open(stream=bytes(pdf_source), filetype="pdf")
        else:
            doc = fitz.open(pdf_source)
        if doc.is_encrypted:
            if not password or not doc.authenticate(password):
                raise ValueError("YES Bank PDF is password protected or password is incorrect")

        p0_text = doc[0].get_text("text") if len(doc) > 0 else ""
        full_text = "\n".join(page.get_text("text") for page in doc)

        name_m = re.search(r"Primary\s+(?:Account\s+)?Holder(?:\s+Name)?\s*:\s*([^\r\n]+)", p0_text, re.I)
        if name_m:
            metadata["borrower_name"] = name_m.group(1).strip()

        acc_m = re.search(r"account\s*(?:number|:)\s*(\d{10,18})", p0_text, re.I)
        if acc_m:
            metadata["account_no"] = acc_m.group(1).strip()

        ifsc_m = re.search(r"IFSC\s*Code\s*:\s*(YESB0[A-Z0-9]{6})", p0_text, re.I)
        if ifsc_m:
            metadata["ifsc"] = ifsc_m.group(1).upper()

        cust_m = re.search(r"Cust(?:omer)?\s*Id\s*:\s*(\d+)", p0_text, re.I)
        if cust_m:
            metadata["cust_id"] = cust_m.group(1).strip()

        br_m = re.search(r"Your\s+Branch\s+Details\s*:\s*\n+Name\s*:\s*([^\r\n]+)", p0_text, re.I)
        if br_m:
            metadata["branch"] = br_m.group(1).strip()

        var_m = re.search(r"Account\s+Variant/\s*Description\s*:\s*([^\r\n]+(?:\n[A-Z]+)?)", p0_text, re.I)
        if var_m:
            metadata["account_type"] = re.sub(r"\s+", " ", var_m.group(1)).strip()

        per_m = re.search(r"Period\s*:\s*From\s+(\d{2}-[A-Za-z]{3}-\d{4})\s+To\s+(\d{2}-[A-Za-z]{3}-\d{4})", p0_text, re.I)
        if per_m:
            metadata["period"] = f"{per_m.group(1)} to {per_m.group(2)}"

        # Summary totals on final transaction page
        open_m = re.search(r"Opening\s+Balance\s*:\s*([\d,]+\.\d{2})", full_text, re.I)
        wdl_m = re.search(r"Total\s+Withdrawals\s*:\s*([\d,]+\.\d{2})", full_text, re.I)
        dep_m = re.search(r"Total\s+Deposits\s*:\s*([\d,]+\.\d{2})", full_text, re.I)
        cls_m = re.search(r"Closing\s+Balance\s*:\s*([\d,]+\.\d{2})", full_text, re.I)
        if open_m:
            metadata["opening_balance"] = float(open_m.group(1).replace(",", ""))
        if wdl_m:
            metadata["total_withdrawals"] = float(wdl_m.group(1).replace(",", ""))
        if dep_m:
            metadata["total_deposits"] = float(dep_m.group(1).replace(",", ""))
        if cls_m:
            metadata["closing_balance"] = float(cls_m.group(1).replace(",", ""))

        for page in doc:
            words = page.get_text("words")
            # Transaction Date column is at x0 ~ 59 (< 120)
            date_words = [w for w in words if w[0] < 120 and _DATE_RE.fullmatch(w[4].strip())]
            date_words.sort(key=lambda w: (w[1], w[0]))
            if not date_words:
                continue

            hdr_bottom_y = max(
                (w[3] for w in words if w[1] < date_words[0][1] and w[4].strip() in _HEADER_WORDS),
                default=0.0,
            )

            footer_y = min(
                (
                    w[1]
                    for w in words
                    if w[1] > date_words[-1][1]
                    and w[0] < 60
                    and w[4].strip() in ("Opening", "Customer", "SMS")
                ),
                default=page.rect.height + 1,
            )

            for idx, dw in enumerate(date_words):
                y = dw[1]
                # First line of Description starts ~10.2pt ABOVE the Transaction Date baseline
                row_top = max(hdr_bottom_y + 0.5, y - 12.0)
                next_y = (date_words[idx + 1][1] - 12.0) if idx + 1 < len(date_words) else footer_y
                if next_y <= row_top:
                    next_y = footer_y

                row_amounts = [
                    w
                    for w in words
                    if abs(w[1] - y) <= 2.5
                    and _AMOUNT_RE.fullmatch(w[4].replace(",", ""))
                    and w[0] > 590
                ]
                debit = credit = balance = 0.0
                for word in row_amounts:
                    amount = float(word[4].replace(",", ""))
                    x0 = word[0]
                    if x0 >= 685:
                        balance = amount
                    elif x0 >= 648:
                        credit = amount
                    else:
                        debit = amount

                if balance <= 0 and debit <= 0 and credit <= 0:
                    continue

                narration_parts = []
                for word in words:
                    x0, y0, _x1, _y1, value = word[:5]
                    value = value.strip()
                    if y0 < row_top or y0 >= next_y or y0 >= footer_y:
                        continue
                    if x0 < 435 or x0 >= 598:
                        continue
                    narration_parts.append((round(y0, 1), x0, value))

                narration = " ".join(
                    item[2] for item in sorted(narration_parts, key=lambda z: (z[0], z[1]))
                )
                narration = re.sub(r"\s+", " ", narration).strip() or "YES Bank transaction"

                txn_date = dw[4].strip()
                iso_date = date_parser(txn_date) if date_parser else _date_iso(txn_date)
                category = (
                    categorize_fn(narration, debit, credit)
                    if categorize_fn
                    else _default_category(narration, debit, credit)
                )
                records.append({
                    "bank": "YES Bank",
                    "account_no": metadata["account_no"],
                    "txn_date": txn_date,
                    "iso_date": iso_date,
                    "narration": narration,
                    "debit": round(debit, 2),
                    "credit": round(credit, 2),
                    "balance": round(balance, 2),
                    "category": category,
                })

        if records:
            first = records[0]
            if metadata["opening_balance"] == 0.0:
                metadata["opening_balance"] = round(first["balance"] + first["debit"] - first["credit"], 2)
            if metadata["closing_balance"] == 0.0:
                metadata["closing_balance"] = records[-1]["balance"]
            if metadata["total_withdrawals"] == 0.0:
                metadata["total_withdrawals"] = round(sum(r["debit"] for r in records), 2)
            if metadata["total_deposits"] == 0.0:
                metadata["total_deposits"] = round(sum(r["credit"] for r in records), 2)
            if not metadata["period"]:
                metadata["period"] = f"{records[0]['txn_date']} to {records[-1]['txn_date']}"
    finally:
        if doc:
            doc.close()
    return records, metadata
