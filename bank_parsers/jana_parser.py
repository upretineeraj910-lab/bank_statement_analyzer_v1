"""Dedicated parser for Jana Small Finance Bank e-statements."""
from __future__ import annotations

import re
from io import BytesIO

import pdfplumber
import pymupdf

from .common import (
    clean_amount,
    is_date,
    is_amount,
    parse_iso_date,
    categorize_transaction,
    _infer_opening_balance,
    _fill_period_from_records,
)


def parse_jana_pdf(pdf_source, password=None):
    """
    Precision Multi-Page Parser for Jana Small Finance Bank Statements.
    Handles reverse-chronological rows, wrapped references, and reversal entries with 0.00 variance.
    """
    metadata = {
        "bank": "Jana Small Finance Bank",
        "borrower_name": "Jana Account Holder",
        "account_no": "",
        "branch": "Jana SFB Branch",
        "sol_id": "",
        "ifsc": "JSFB0000000",
        "cust_id": "",
        "email": "",
        "mobile": "",
        "account_type": "Savings Account",
        "period": "",
        "opening_balance": 0.0,
        "closing_balance": 0.0,
        "total_withdrawals": 0.0,
        "total_deposits": 0.0
    }

    pages_text = []
    try:
        doc = pymupdf.open(stream=pdf_source if isinstance(pdf_source, bytes) else None,
                           filename=pdf_source if isinstance(pdf_source, str) else None)
        if doc.is_encrypted and password:
            doc.authenticate(password)
        p0_text = doc[0].get_text()

        name_m = re.search(r'\b(JSFB0[A-Z0-9]{6})\b\s*\n+([A-Z][A-Z\s\.]{2,45})\n', p0_text) or re.search(r'JANA SMALL FINANCE BANK\s*\n+([A-Z\s\.]{3,45})\n', p0_text)
        if name_m:
            metadata["borrower_name"] = name_m.group(name_m.lastindex).strip()

        acc_m = re.search(r'Account Number\s*[:\s]*([0-9]+)', p0_text, re.I)
        if acc_m:
            metadata["account_no"] = acc_m.group(1).strip()

        ifsc_m = re.search(r'\b(JSFB0[A-Z0-9]{6})\b', p0_text)
        if ifsc_m:
            metadata["ifsc"] = ifsc_m.group(1).strip()

        br_m = re.search(r'Branch Name\s*[:\s]*([^\n\r]+)', p0_text, re.I)
        if br_m:
            metadata["branch"] = br_m.group(1).strip()

        per_m = re.search(r'Statement Period\s*[:\s]*([0-9/]+\s*to\s*[0-9/]+)', p0_text, re.I)
        if per_m:
            metadata["period"] = per_m.group(1).strip()

        mob_m = re.search(r'Mobile No\s*[:\s]*([0-9+]+)', p0_text, re.I)
        if mob_m:
            metadata["mobile"] = mob_m.group(1).strip()

        email_m = re.search(r'Email Id\s*[:\s]*([^\s\n]+@[^\s\n]+)', p0_text, re.I)
        if email_m:
            metadata["email"] = email_m.group(1).strip()

        for page in doc[1:]:
            pages_text.append(page.get_text() or "")
        doc.close()
    except Exception as e:
        print(f"Jana Metadata error: {e}")

    pat = re.compile(r'(\d{2}/\d{2}/\d{4})\s+([A-Z0-9\s\-/]+?)\s+([\d,]+\.\d{2})\s+(-?[\s\xa0]*[\d,]+\.\d{2})\s*(-?[\s\xa0]*[\d,]+\.\d{2})')
    records_rev = []

    for pt in pages_text:
        pt = pt.split("As per RBI circular")[0]
        pt = re.sub(r'Account Relationship Summary\s*JANA SMALL FINANCE BANK', '', pt, flags=re.I)
        pt = re.sub(r'Txn Date\s+Narration\s+Reference\s+Deposits\s+Balance\s*Withdrawal', '', pt, flags=re.I)
        matches = list(pat.finditer(pt))
        prev_end = 0
        for m in matches:
            narr = re.sub(r'\s+', ' ', pt[prev_end:m.start()]).strip()
            prev_end = m.end()
            dt, ref, dep_s, bal_s, wd_s = m.groups()
            ref_clean = re.sub(r'\s+', '', ref)
            dep = float(re.sub(r'[\s\xa0,]', '', dep_s))
            bal = float(re.sub(r'[\s\xa0,]', '', bal_s))
            wd = float(re.sub(r'[\s\xa0,]', '', wd_s))
            if ref_clean and ref_clean not in narr:
                narr = f"{narr} Ref:{ref_clean}".strip()

            records_rev.append({
                "bank": "Jana Small Finance Bank",
                "account_no": metadata["account_no"],
                "txn_date": dt,
                "iso_date": parse_iso_date(dt),
                "narration": narr,
                "debit": wd,
                "credit": dep,
                "balance": bal,
                "category": categorize_transaction(narr, wd, dep)
            })

    records = list(reversed(records_rev))
    if records:
        first = records[0]
        metadata["opening_balance"] = round(first["balance"] + first["debit"] - first["credit"], 2)
        metadata["closing_balance"] = records[-1]["balance"]
        metadata["total_withdrawals"] = round(sum(r["debit"] for r in records), 2)
        metadata["total_deposits"] = round(sum(r["credit"] for r in records), 2)
        _fill_period_from_records(metadata, records)

    return records, metadata
