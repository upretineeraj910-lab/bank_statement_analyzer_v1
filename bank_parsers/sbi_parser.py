"""Dedicated parser for SBI Bank (State Bank of India) Savings & Loan e-statements."""
from __future__ import annotations

import re
from datetime import datetime
import pymupdf


def _clean_amt(val: str) -> float:
    if not val or not str(val).strip():
        return 0.0
    s = str(val).strip().upper().replace(",", "").replace(" ", "")
    is_dr = s.endswith("DR")
    s = re.sub(r"(?:CR|DR)$", "", s)
    try:
        num = float(s)
        return -abs(num) if is_dr else num
    except ValueError:
        return 0.0


def _iso_date(date_str: str) -> str:
    s = str(date_str or "").strip()
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y", "%d-%m-%y"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return s


def _cat_txn(narr: str, debit: float, credit: float) -> str:
    try:
        from analyzer_engine import categorize_transaction
        return categorize_transaction(narr, debit, credit)
    except Exception:
        u = narr.upper()
        if any(k in u for k in ("LOAN", "EMI", "INTEREST", "ADVANCE:LOAN")):
            return "EMI_LOAN" if debit > 0 else "LOAN_DISBURSEMENT"
        return "GENERAL"


def parse_sbi_pdf(pdf_source, password=None):
    metadata = {
        "bank": "SBI Bank",
        "borrower_name": "SBI Account Holder",
        "account_no": "",
        "branch": "SBI Branch",
        "sol_id": "",
        "ifsc": "SBIN0000000",
        "cust_id": "",
        "email": "",
        "mobile": "",
        "account_type": "REGULAR SB CHQ-INDIVIDUALS",
        "period": "",
        "opening_balance": 0.0,
        "closing_balance": 0.0,
        "total_withdrawals": 0.0,
        "total_deposits": 0.0,
    }

    all_text = ""
    doc = None
    try:
        if isinstance(pdf_source, (bytes, bytearray)):
            doc = pymupdf.open(stream=bytes(pdf_source), filetype="pdf")
        else:
            doc = pymupdf.open(pdf_source)
        if doc.is_encrypted and password:
            doc.authenticate(password)

        p0_text = doc[0].get_text()

        # Borrower name (skip "Customer XXXXXXX6506" line if present)
        for m in re.finditer(r"(?m)^([A-Z][A-Z\s\.]{2,45})$", p0_text):
            cand = m.group(1).strip()
            if cand in ("ACCOUNT SUMMARY", "STATEMENT OF ACCOUNT", "STATE BANK OF INDIA", "OWN & JOIN"):
                continue
            if cand.startswith("CUSTOMER ") or cand.startswith("KARUR") or "ROAD" in cand or "STREET" in cand or "TAMIL" in cand:
                continue
            metadata["borrower_name"] = cand.replace(".", " ").strip()
            metadata["borrower_name"] = re.sub(r"\s+", " ", metadata["borrower_name"])
            break

        if metadata["borrower_name"] == "SBI Account Holder":
            name_m = re.search(r"Welcome:\s*(?:Customer\s+\S+\s*)?\n+([^\n\r]+)", p0_text)
            if name_m:
                metadata["borrower_name"] = name_m.group(1).replace(".", "").strip()

        # Account Number (Savings & Loan formats)
        acc_m = (
            re.search(r":Account\s*No(?:umber)?\s*\n+([0-9]+)", p0_text, re.I)
            or re.search(r"Account\s*No(?:umber)?\s*:\s*([0-9]+)", p0_text, re.I)
        )
        if acc_m:
            metadata["account_no"] = acc_m.group(1).strip()

        # IFSC Code
        ifsc_m = (
            re.search(r":IFSC\s*Code\s*\n+([A-Za-z0-9]+)", p0_text, re.I)
            or re.search(r"IFSC\s*Code\s*:\s*([A-Za-z0-9]+)", p0_text, re.I)
            or re.search(r"\b(SBIN0[A-Z0-9]{6})\b", p0_text)
        )
        if ifsc_m:
            metadata["ifsc"] = ifsc_m.group(1).strip()

        # Branch Name & Code
        br_m = re.search(r"Branch\s*Name\s*:\s*([^\n\r]+)", p0_text, re.I)
        if br_m:
            metadata["branch"] = br_m.group(1).strip()
        else:
            sb_m = re.search(r"State Bank of India\s*\n+([^\n\r]+)", p0_text)
            if sb_m:
                metadata["branch"] = sb_m.group(1).strip()

        sol_m = re.search(r"Branch\s*Code\s*[:\n]+\s*([0-9]+)", p0_text, re.I)
        if sol_m:
            metadata["sol_id"] = sol_m.group(1).strip()

        # CIF Number
        cif_m = (
            re.search(r":CIF\s*(?:NO|Number)\s*\n+([0-9]+)", p0_text, re.I)
            or re.search(r"CIF\s*(?:NO|Number)\s*:\s*([0-9]+)", p0_text, re.I)
        )
        if cif_m:
            metadata["cust_id"] = cif_m.group(1).strip()

        # Product / Account Type
        prod_m = (
            re.search(r":Product\s*\n+([^\n\r]+)", p0_text, re.I)
            or re.search(r"Product\s*:\s*([^\n\r]+)", p0_text, re.I)
        )
        if prod_m:
            metadata["account_type"] = prod_m.group(1).strip()

        email_m = re.search(r"([a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)", p0_text)
        if email_m:
            metadata["email"] = email_m.group(1).strip()

        per_m = (
            re.search(r"Statement\s*(?:From)?\s*[:\n]+\s*([0-9/-]+)\s*to\s*([0-9/-]+)", p0_text, re.I)
        )
        if per_m:
            metadata["period"] = f"{per_m.group(1)} to {per_m.group(2)}"

        last_page_text = doc[-1].get_text()
        sum_m = re.search(
            r"([\d,]+\.\d{2}(?:CR|DR)?)\s+(\d+)\s+(\d+)\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2}(?:CR|DR)?)",
            last_page_text,
            re.I,
        )
        if sum_m:
            metadata["opening_balance"] = _clean_amt(sum_m.group(1))
            metadata["total_withdrawals"] = _clean_amt(sum_m.group(4))
            metadata["total_deposits"] = _clean_amt(sum_m.group(5))
            metadata["closing_balance"] = _clean_amt(sum_m.group(6))

        for page in doc:
            all_text += "\n" + page.get_text()
    except Exception as e:
        print(f"SBI Metadata error: {e}")
    finally:
        if doc:
            doc.close()

    lines = all_text.split("\n")
    date_pat = re.compile(r"^\d{2}[/-]\d{2}[/-]\d{4}\b")
    num_pat = re.compile(r"^-?[\d,]+\.\d{2}(?:CR|DR)?$", re.I)

    ignore_prefixes = (
        "Account Summary", "Welcome:", "Date of Statement", "Uncleared Amount",
        "Clear Balance", "+MOD Bal", "Lien", "Limit", "Monthly Avg Balance",
        "Interest Rate", "Drawing Power", "Account open Date", "Branch Code",
        "Branch Email", "Branch Phone", ":CIF", ":Account", ":Currency",
        ":IFSC", ":Product", ":Nominee", "Statement From", "Statement :",
        "CKYCR Number", "MICR Code", "STATEMENT OF ACCOUNT", "State Bank of India",
        "Branch Name", "Txn Date", "Post Date", "Value Date", "Description",
        "Details", "Ref No", "Debit", "Credit", "Balance", "Page no",
        "Please do not share", "If your account", "This is a computer",
        "Sanctioned Amount", "Outstanding Amount", "Loan Term", "Remaining Tenure",
        "EMI", "Ownership", "As on ", "Customer ",
    )

    txn_blocks = []
    curr_block = []
    for line in lines:
        l_str = line.strip()
        if not l_str:
            continue
        if "Statement Summary:" in l_str or "Brought Forward" in l_str:
            if curr_block:
                txn_blocks.append(curr_block)
                curr_block = []
            break
        if any(l_str.startswith(h) for h in ignore_prefixes):
            continue
        if date_pat.match(l_str):
            if curr_block:
                txn_blocks.append(curr_block)
            curr_block = [l_str]
        elif curr_block:
            curr_block.append(l_str)

    if curr_block:
        txn_blocks.append(curr_block)

    raw_rows = []
    for block in txn_blocks:
        full_block_text = " ".join(block)
        tokens = full_block_text.split()
        if not tokens or not date_pat.match(tokens[0]):
            continue

        txn_date = tokens[0]
        num_indices = [i for i, t in enumerate(tokens) if num_pat.match(t)]
        if len(num_indices) < 2:
            continue

        balance = _clean_amt(tokens[num_indices[-1]])
        amt = abs(_clean_amt(tokens[num_indices[-2]]))

        start_idx = 2 if (len(tokens) > 1 and date_pat.match(tokens[1])) else 1
        narr_tokens = [t for t in tokens[start_idx:num_indices[-2]] if t != "-"]
        narration = re.sub(r"\s+", " ", " ".join(narr_tokens)).strip()

        raw_rows.append({
            "txn_date": txn_date,
            "iso_date": _iso_date(txn_date),
            "narration": narration,
            "amt": amt,
            "balance": balance,
        })

    if not raw_rows:
        return [], metadata

    # Detect reverse-chronological order (common in SBI Loan & YONO statements)
    # Check if reversing makes running balances strictly reconcile row-by-row
    is_loan_stmt = "LOAN" in metadata["account_type"].upper() or any(r["balance"] < 0 for r in raw_rows)
    if len(raw_rows) >= 2:
        # Compare forward vs reversed balance continuity
        def _continuity_score(rows_seq):
            hits = 0
            for idx in range(1, len(rows_seq)):
                diff = round(rows_seq[idx]["balance"] - rows_seq[idx - 1]["balance"], 2)
                if abs(abs(diff) - rows_seq[idx]["amt"]) <= 0.05:
                    hits += 1
            return hits

        if _continuity_score(list(reversed(raw_rows))) > _continuity_score(raw_rows):
            raw_rows = list(reversed(raw_rows))

    # Infer opening balance for first row
    first_r = raw_rows[0]
    if metadata["opening_balance"] == 0.0:
        if is_loan_stmt and round(first_r["balance"] + first_r["amt"], 2) == 0.0:
            # Loan account starts at ₹0.00 before first charge/disbursal
            metadata["opening_balance"] = 0.0
        else:
            # Check relation with second row if available
            if len(raw_rows) >= 2:
                # First row's own balance minus/plus its amount
                cand_cr_open = round(first_r["balance"] - first_r["amt"], 2)
                cand_dr_open = round(first_r["balance"] + first_r["amt"], 2)
                credit_hint = any(k in first_r["narration"].upper() for k in ("NEFT CR", "SALARY", "INT.PD", "REFUND", "DEPOSIT"))
                metadata["opening_balance"] = cand_cr_open if credit_hint else cand_dr_open
            else:
                metadata["opening_balance"] = round(first_r["balance"] + first_r["amt"], 2)

    records = []
    prev_balance = metadata["opening_balance"]

    for r in raw_rows:
        balance = r["balance"]
        amt = r["amt"]
        narration = r["narration"]
        diff = round(balance - prev_balance, 2)

        if diff > 0:
            credit = amt
            debit = 0.0
        else:
            debit = amt
            credit = 0.0

        prev_balance = balance
        records.append({
            "bank": "SBI Bank",
            "account_no": metadata["account_no"],
            "txn_date": r["txn_date"],
            "iso_date": r["iso_date"],
            "narration": narration,
            "debit": debit,
            "credit": credit,
            "balance": balance,
            "category": _cat_txn(narration, debit, credit),
        })

    if records:
        metadata["closing_balance"] = records[-1]["balance"]
        metadata["total_withdrawals"] = round(sum(r["debit"] for r in records), 2)
        metadata["total_deposits"] = round(sum(r["credit"] for r in records), 2)
        if not metadata["period"]:
            dates = sorted(r["iso_date"] for r in records if r.get("iso_date"))
            if dates:
                metadata["period"] = f"{dates[0]} to {dates[-1]}"

    return records, metadata