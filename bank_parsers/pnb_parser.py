"""Dedicated parser for Punjab National Bank (PNB) e-statements."""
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


def parse_pnb_pdf(pdf_source, password=None):
    metadata = {
        "bank": "Punjab National Bank",
        "borrower_name": "PNB Account Holder",
        "account_no": "",
        "branch": "PNB Branch",
        "sol_id": "",
        "ifsc": "PUNB0000000",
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

    raw_text = ""
    try:
        doc = pymupdf.open(stream=pdf_source if isinstance(pdf_source, bytes) else None,
                           filename=pdf_source if isinstance(pdf_source, str) else None)
        if doc.is_encrypted and password:
            doc.authenticate(password)
        p0_text = doc[0].get_text()

        br_m = re.search(r'Branch Name:\s*([^\n\r]+)', p0_text, re.I)
        if br_m:
            metadata["branch"] = br_m.group(1).strip()

        ifsc_m = re.search(r'IFSC:\s*([A-Z0-9]+)', p0_text, re.I)
        if ifsc_m:
            metadata["ifsc"] = ifsc_m.group(1).strip()

        name_m = re.search(r'Customer Name:\s*([^\n\r]+)', p0_text, re.I)
        if name_m:
            metadata["borrower_name"] = name_m.group(1).strip()

        acc_m = re.search(r'Statement of Account:\s*([0-9]+)', p0_text, re.I)
        if acc_m:
            metadata["account_no"] = acc_m.group(1).strip()

        per_m = re.search(r'For Period:\s*([0-9-]+)\s*to\s*([0-9-]+)', p0_text, re.I)
        if per_m:
            metadata["period"] = f"{per_m.group(1)} to {per_m.group(2)}"

        for page in doc:
            raw_text += "\n" + page.get_text()
        doc.close()
    except Exception as e:
        print(f"PNB Metadata error: {e}")

    raw_text = re.sub(r'Date:\s*\d{2}/\d{2}/\d{4}\s+\d{2}:\d{2}:\d{2}\s+Page\s+\d+', ' ', raw_text)
    raw_text = re.sub(r'\*\*\*Generated through PNB ONE\*\*\*.*?Inter Sol\(##\)', ' ', raw_text, flags=re.S)
    raw_text = re.sub(r'QAB:Quarterly Average Balances.*?SALE', ' ', raw_text, flags=re.S)

    txn_pat = re.compile(r'(?m)^(\d{2}/\d{2}/\d{4})\s+(?:(\S+)\s+)?([\d,]+\.\d{1,2})\s+(CR|DR)\s+([\d,]+\.\d{1,2})\s*(.*)$')
    matches = list(txn_pat.finditer(raw_text))

    records_rev = []
    for idx, m in enumerate(matches):
        dt, inst_id, amt_s, typ, bal_s, rem1 = m.groups()
        end_pos = matches[idx + 1].start() if idx + 1 < len(matches) else len(raw_text)
        extra_rem = raw_text[m.end():end_pos].replace('\n', ' ').strip()
        narr = re.sub(r'\s+', ' ', f"{rem1} {extra_rem}").strip()
        if inst_id and inst_id not in narr:
            narr = f"{narr} Ref:{inst_id}".strip()

        amt = clean_amount(amt_s)
        bal = clean_amount(bal_s)
        credit = amt if typ == "CR" else 0.0
        debit = amt if typ == "DR" else 0.0

        records_rev.append({
            "bank": "Punjab National Bank",
            "account_no": metadata["account_no"],
            "txn_date": dt,
            "iso_date": parse_iso_date(dt),
            "narration": narr,
            "debit": debit,
            "credit": credit,
            "balance": bal,
            "category": categorize_transaction(narr, debit, credit)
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
