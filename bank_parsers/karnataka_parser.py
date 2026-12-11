"""Dedicated parser for Karnataka Bank text-based e-statements (PyMuPDF)."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Callable, Optional

import fitz

_DATE_RE = re.compile(r"^\d{2}-\d{2}-\d{4}$")
_AMOUNT_RE = re.compile(r"^\d[\d,]*\.\d{2}$")
_HEADER_WORDS = {
    "Date", "Particulars", "Instrument", "No",
    "Withdrawals", "Deposits", "Balance",
}


def _date_iso(value: str) -> str:
    try:
        return datetime.strptime(value, "%d-%m-%Y").date().isoformat()
    except ValueError:
        return ""


def _default_category(narration: str, debit: float, credit: float) -> str:
    text = narration.upper()
    if any(x in text for x in ("ACHINWDR", "CHOLAMANDALAM", "TP ACH", "EMI", "LOAN", "NACH")):
        return "EMI_LOAN"
    if "NEFT-" in text and credit >= 10000:
        return "SALARY"
    if any(x in text for x in ("NFS-CWDR", "ATM-CWDR", "CASH DEPOSIT")):
        return "CASH_TXN"
    return "GENERAL"


def parse_karnataka_pdf(
    pdf_source,
    password: Optional[str] = None,
    categorize_fn: Optional[Callable] = None,
    date_parser: Optional[Callable] = None,
):
    metadata = {
        "bank": "Karnataka Bank",
        "borrower_name": "Karnataka Bank Account Holder",
        "account_no": "",
        "branch": "Karnataka Bank Branch",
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
    open_bal: Optional[float] = None
    close_bal: Optional[float] = None
    doc = None

    try:
        if isinstance(pdf_source, (bytes, bytearray)):
            doc = fitz.open(stream=bytes(pdf_source), filetype="pdf")
        else:
            doc = fitz.open(pdf_source)
        if doc.is_encrypted:
            if not password or not doc.authenticate(password):
                raise ValueError("Karnataka Bank PDF is password protected or password is incorrect")

        p0_text = doc[0].get_text("text") if len(doc) > 0 else ""

        acc_m = re.search(r"Statement\s+for\s+A/c\s+([*\dX]{8,20})", p0_text, re.I)
        if acc_m:
            metadata["account_no"] = acc_m.group(1).strip()

        per_m = re.search(
            r"Between\s+(\d{2}-\d{2}-\d{4})\s+and\s+(\d{2}-\d{2}-\d{4})",
            p0_text,
            re.I,
        )
        if per_m:
            metadata["period"] = f"{per_m.group(1)} to {per_m.group(2)}"

        ifsc_m = re.search(r"IFSC\s*Code\s*[:\n]+\s*(KARB0[A-Z0-9]{6})", p0_text, re.I)
        if ifsc_m:
            metadata["ifsc"] = ifsc_m.group(1).upper()

        br_code_m = re.search(r"Branch\s*Code\s*[:\n]+\s*(\d+)", p0_text, re.I)
        if br_code_m:
            metadata["sol_id"] = br_code_m.group(1).strip()

        br_name_m = re.search(r"Branch\s*Name\s*[:\n]+\s*([^\r\n:]+)", p0_text, re.I)
        if br_name_m:
            metadata["branch"] = br_name_m.group(1).strip()

        cust_m = re.search(r"Customer\s*ID\s*[:\n]+\s*([*\dX]+)", p0_text, re.I)
        if cust_m:
            metadata["cust_id"] = cust_m.group(1).strip()

        # Borrower Name on Page 1 (aligned at x0 ~ 107, y0 ~ 167 next to "Name :")
        if len(doc) > 0:
            p0_words = doc[0].get_text("words")
            name_label_ys = [
                w[1] for w in p0_words if w[4].strip() == "Name" and w[0] < 80
            ]
            if name_label_ys:
                ny = name_label_ys[0]
                name_tokens = [
                    (w[0], w[4].strip())
                    for w in p0_words
                    if abs(w[1] - ny) <= 3.0 and 100 <= w[0] <= 290 and w[4].strip() != ":"
                ]
                cand = " ".join(t for _, t in sorted(name_tokens)).strip()
                if cand:
                    metadata["borrower_name"] = cand

        for page in doc:
            words = page.get_text("words")

            # Capture Opening Balance (Page 1) & Closing Balance (Last Page)
            for w in words:
                if w[4].strip() == "Opening" and 420 <= w[0] <= 450:
                    oy = w[1]
                    for aw in words:
                        if abs(aw[1] - oy) <= 2.5 and aw[0] >= 515 and _AMOUNT_RE.fullmatch(aw[4].replace(",", "")):
                            open_bal = float(aw[4].replace(",", ""))
                if w[4].strip() == "Closing" and 420 <= w[0] <= 450:
                    cy = w[1]
                    for aw in words:
                        if abs(aw[1] - cy) <= 2.5 and aw[0] >= 515 and _AMOUNT_RE.fullmatch(aw[4].replace(",", "")):
                            close_bal = float(aw[4].replace(",", ""))

            # Date column is at x0 ~ 25.0 (< 65)
            date_words = [
                w for w in words if w[0] < 65 and _DATE_RE.fullmatch(w[4].strip())
            ]
            date_words.sort(key=lambda w: (w[1], w[0]))
            if not date_words:
                continue

            hdr_bottom_y = max(
                (w[3] for w in words if w[1] < date_words[0][1] and w[4].strip() in _HEADER_WORDS),
                default=0.0,
            )
            for w in words:
                if w[4].strip() == "Opening" and 420 <= w[0] <= 450 and w[1] < date_words[0][1]:
                    hdr_bottom_y = max(hdr_bottom_y, w[3] + 0.5)

            footer_candidates = [
                w[1]
                for w in words
                if w[1] > date_words[-1][1]
                and (
                    (w[4].strip() == "Closing" and 420 <= w[0] <= 450)
                    or (w[4].strip() == "Page" and w[0] > 480)
                    or (w[4].strip() == "This" and w[0] < 200)
                )
            ]
            footer_y = min(footer_candidates, default=page.rect.height + 1)

            for idx, dw in enumerate(date_words):
                y = dw[1]
                row_top = max(hdr_bottom_y + 0.5, y - 5.0)
                next_y = (date_words[idx + 1][1] - 5.0) if idx + 1 < len(date_words) else footer_y
                if next_y <= row_top:
                    next_y = footer_y

                # Balance can sit ~1pt above Date baseline (y0=368.9 vs date y0=369.9), so use <= 3.0
                row_amounts = [
                    w
                    for w in words
                    if abs(w[1] - y) <= 3.0
                    and _AMOUNT_RE.fullmatch(w[4].replace(",", ""))
                    and w[0] > 360
                ]
                debit = credit = balance = 0.0
                for word in row_amounts:
                    amount = float(word[4].replace(",", ""))
                    x0 = word[0]
                    if x0 >= 515:
                        balance = amount
                    elif x0 >= 440:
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
                    if x0 < 68 or x0 >= 360:
                        continue
                    narration_parts.append((round(y0, 1), x0, value))

                narration = " ".join(
                    item[2] for item in sorted(narration_parts, key=lambda z: (z[0], z[1]))
                )
                narration = re.sub(r"\s+", " ", narration).strip() or "Karnataka Bank transaction"

                txn_date = dw[4].strip()
                iso_date = date_parser(txn_date) if date_parser else _date_iso(txn_date)
                category = (
                    categorize_fn(narration, debit, credit)
                    if categorize_fn
                    else _default_category(narration, debit, credit)
                )
                records.append({
                    "bank": "Karnataka Bank",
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
            metadata["opening_balance"] = (
                round(open_bal, 2)
                if open_bal is not None
                else round(first["balance"] + first["debit"] - first["credit"], 2)
            )
            metadata["closing_balance"] = (
                round(close_bal, 2) if close_bal is not None else records[-1]["balance"]
            )
            metadata["total_withdrawals"] = round(sum(r["debit"] for r in records), 2)
            metadata["total_deposits"] = round(sum(r["credit"] for r in records), 2)
            if not metadata["period"]:
                metadata["period"] = f"{records[0]['txn_date']} to {records[-1]['txn_date']}"
    finally:
        if doc:
            doc.close()
    return records, metadata