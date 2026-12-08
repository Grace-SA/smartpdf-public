"""Opt-in Excel arithmetic for decimal literals in explicitly labelled quantity columns."""

from decimal import Decimal
import re

QUANTITIES = {
    "qty",
    "quantity",
    "count",
    "units",
    "amount",
    "total",
    "subtotal",
    "price",
    "unit price",
    "cost",
    "balance",
    "printed total",
    "数量",
    "件数",
    "金额",
    "总额",
    "单价",
    "合计",
}


def mark_quantities(tables):
    for table in tables:
        if table.get("method") not in ("ordinary", "source-checked-visual"):
            continue
        cells = table["cells"]
        headers = table.get("headerRows", 1)
        columns = {
            c["c"]
            for c in cells
            if c["r"] == headers - 1
            and c["rs"] == c["cs"] == 1
            and c["text"].strip().casefold() in QUANTITIES
            and not c.get("review")
        }
        for cell in cells:
            if (
                cell["c"] not in columns
                or cell["r"] < headers
                or cell["cs"] != 1
                or cell.get("review")
            ):
                continue
            text = cell["text"]
            if len(text) > 18 or not re.fullmatch(
                r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?", text
            ):
                continue
            # Long identifiers, leading zeros, dates, locale-dependent separators,
            # signed zero and values beyond Excel precision retain their exact text.
            digits = text.replace("-", "").replace(".", "")
            decimals = len(text.partition(".")[2])
            if (
                len(digits) > 15
                or decimals > 12
                or (decimals == 3 and len(text.split(".")[0].lstrip("-")) <= 3)
            ):
                continue
            value = Decimal(text)
            if (
                (text.startswith("-") and value == 0)
                or float(value) == 0
                and value != 0
            ):
                continue
            cell["excelNumber"] = int(value) if not decimals else float(value)
            cell["excelFormat"] = "0" if not decimals else "0." + "0" * decimals
