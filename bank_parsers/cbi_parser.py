"""Dedicated parser for Central Bank of India text-based e-statements (PyMuPDF)."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Callable, Optional

import fitz

_DATE_RE = re.compile(r"^\d{2}/\d{2}/\d{4}$")
_AMOUNT_RE = re.compile(r"^\d[\d,]*\.\d{2}$")
_HEADER_WORDS = {
    "Post", "Date", "Value", "Branch", "Code", "Cheque", "Number",
    "Transaction", "Description", "Debit", "Credit", "Balance",
}


def _date_iso(value: str) -> str:
    try:
        return datetime.strptime(value, "%d/%m/%Y").date().isoformat()
    except ValueError:
        return ""


def _default_category(narration: str, debit: float, credit: float) -> str:
    text = narration.upper()
    if any(x in text for x in ("ADITYA BIRLA", "EMI", "LOAN", "NACH", "ACH")):
        return "EMI_LOAN"
    if any(x in text for x in ("ZERODHA", "ANGEL", "GROWW", "UPSTOX", "CDSL", "NSDL")):
        return "STOCK_TRADING"
    if any(x in text for x in ("NEFT", "RTGS", "IMPS", "UPI")):
        return "TRANSFER"
    return "GENERAL"


def parse_cbi_pdf(
    pdf_source,
    password: Optional[str] = None,
    categorize_fn: Optional[Callable] = None,
    date_parser: Optional[Callable] = None,
):
    metadata = {
        "bank": "Central Bank of India",
        "borrower_name": "CBI Account Holder",
        "account_no": "",
        "branch": "Central Bank of India Branch",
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
                raise ValueError("Central Bank of India PDF is password protected or password is incorrect")

        p0_text = doc[0].get_text("text") if len(doc) > 0 else ""

        acc = re.search(r"Account\s*Number\s*:\s*(\d{8,18})", p0_text, re.I)
        if acc:
            metadata["account_no"] = acc.group(1).strip()

        ifsc = re.search(r"IFSC\s*Code\s*:\s*(CBIN0[A-Z0-9]{6})", p0_text, re.I)
        if ifsc:
            metadata["ifsc"] = ifsc.group(1).upper()

        br_code = re.search(r"Branch\s*Code\s*:\s*(\d+)", p0_text, re.I)
        if br_code:
            metadata["sol_id"] = br_code.group(1).strip()

        br_m = re.search(r"Central Bank of India\s*\n+([^\n\r]+)", p0_text, re.I)
        if br_m and "1911" not in br_m.group(1):
            metadata["branch"] = br_m.group(1).strip()

        prod_m = re.search(r"Product\s*Type\s*:\s*([^\r\n]+)", p0_text, re.I)
        if prod_m:
            metadata["account_type"] = prod_m.group(1).strip()

        email_m = re.search(r"Email\s*:\s*([^\r\n\s]+)", p0_text, re.I)
        if email_m:
            metadata["email"] = email_m.group(1).strip()

        per_m = re.search(r"STATEMENT\s+OF\s+ACCOUNT\s+from\s+(\d{2}/\d{2}/\d{4})\s+to\s+(\d{2}/\d{2}/\d{4})", p0_text, re.I)
        if per_m:
            metadata["period"] = f"{per_m.group(1)} to {per_m.group(2)}"

        # Customer name appears on left block just below Product Type (x0 < 200, y0 around 125..155)
        if len(doc) > 0:
            p0_words = doc[0].get_text("words")
            name_lines = {}
            for w in p0_words:
                if w[0] < 220 and 125 <= w[1] <= 155:
                    y_key = round(w[1], 1)
                    name_lines.setdefault(y_key, []).append((w[0], w[4]))
            for y_k in sorted(name_lines.keys()):
                cand = " ".join(t for _, t in sorted(name_lines[y_k])).strip()
                if cand and re.match(r"^[A-Z][A-Z\s\.]{3,45}$", cand):
                    metadata["borrower_name"] = cand
                    break

        for page in doc:
            words = page.get_text("words")
            # Post Date column is at x0 ~ 22.0 (< 70)
            date_words = [w for w in words if w[0] < 70 and _DATE_RE.fullmatch(w[4].strip())]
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
                    and w[4].strip() in ("*", "Statement", "Unless", "END")
                ),
                default=page.rect.height + 1,
            )

            for idx, dw in enumerate(date_words):
                y = dw[1]
                # Description starts on the date baseline and wraps downward
                row_top = max(hdr_bottom_y + 0.5, y - 4.0)
                next_y = (date_words[idx + 1][1] - 4.0) if idx + 1 < len(date_words) else footer_y
                if next_y <= row_top:
                    next_y = footer_y

                row_amounts = [
                    w
                    for w in words
                    if abs(w[1] - y) <= 2.5
                    and _AMOUNT_RE.fullmatch(w[4].replace(",", ""))
                    and w[0] > 350
                ]
                debit = credit = balance = 0.0
                for word in row_amounts:
                    amount = float(word[4].replace(",", ""))
                    x0 = word[0]
                    if x0 >= 490:
                        balance = amount
                    elif x0 >= 425:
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
                    if x0 < 230 or x0 >= 355:
                        continue
                    narration_parts.append((round(y0, 1), x0, value))

                narration = " ".join(
                    item[2] for item in sorted(narration_parts, key=lambda z: (z[0], z[1]))
                )
                narration = re.sub(r"\s+", " ", narration).strip() or "Central Bank of India transaction"

                txn_date = dw[4].strip()
                iso_date = date_parser(txn_date) if date_parser else _date_iso(txn_date)
                category = (
                    categorize_fn(narration, debit, credit)
                    if categorize_fn
                    else _default_category(narration, debit, credit)
                )
                records.append({
                    "bank": "Central Bank of India",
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
            metadata["opening_balance"] = round(first["balance"] + first["debit"] - first["credit"], 2)
            metadata["closing_balance"] = records[-1]["balance"]
            metadata["total_withdrawals"] = round(sum(r["debit"] for r in records), 2)
            metadata["total_deposits"] = round(sum(r["credit"] for r in records), 2)
            if not metadata["period"]:
                metadata["period"] = f"{records[0]['txn_date']} to {records[-1]['txn_date']}"
    finally:
        if doc:
            doc.close()
    return records, metadata
