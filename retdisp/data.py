"""Load the returns and lots CSV files."""
import csv
import re
from datetime import date

RETURN_COLUMNS = ("return_id", "line", "item", "item_class", "reason", "package",
                  "lot", "qty", "unit_value", "ship_date", "received_date")
LOT_COLUMNS = ("lot", "item", "status", "expiry_date")

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class DataError(Exception):
    """A CSV file cannot be read or has a wrong header."""


def parse_date(text):
    """Parse YYYY-MM-DD only. Return None when the text is not a valid date."""
    if not _DATE.match(text or ""):
        return None
    try:
        return date(int(text[:4]), int(text[5:7]), int(text[8:]))
    except ValueError:
        return None


def _read(path, columns):
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            missing = [c for c in columns if c not in (reader.fieldnames or [])]
            if missing:
                raise DataError("%s: missing column(s): %s" % (path, ", ".join(missing)))
            return [{c: (row.get(c) or "").strip() for c in columns} for row in reader]
    except OSError as e:
        raise DataError("cannot read %s: %s" % (path, e.strerror or e))
    except (UnicodeDecodeError, csv.Error) as e:
        raise DataError("cannot parse %s: %s" % (path, e))


def load_returns(path):
    """Return a list of return lines (dicts of text values)."""
    return _read(path, RETURN_COLUMNS)


def load_lots(path):
    """Return a dict: (lot, item) -> (status, expiry_date text)."""
    lots = {}
    for row in _read(path, LOT_COLUMNS):
        key = (row["lot"], row["item"])
        if key in lots:
            raise DataError("%s: duplicate lot and item pair %s / %s" % (path, key[0], key[1]))
        lots[key] = (row["status"], row["expiry_date"])
    return lots
