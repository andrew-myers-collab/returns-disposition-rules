# returns-disposition-rules

[![ci](https://github.com/andrew-myers-collab/returns-disposition-rules/actions/workflows/ci.yml/badge.svg)](https://github.com/andrew-myers-collab/returns-disposition-rules/actions/workflows/ci.yml)

Returned goods are often sorted by habit, so two people make different decisions on the same return and nobody can later show why an item went back to stock. This tool decides restock, rework, quarantine, or scrap for each return line from a versioned JSON rule file. It records, for each decision, the rule that fired, the facts that rule tested, and the hash of the rule file. Python 3, standard library only.

## Quick start

```
python tools/gen_samples.py
python -m retdisp decide --rules samples/rules_v1.json --returns samples/returns.csv --lots samples/lots.csv --as-of 2026-11-30
python -m retdisp lint --rules samples/rules_v1.json
python -m retdisp coverage --rules samples/rules_v1.json
python -m retdisp diff --old samples/rules_v1.json --new samples/rules_v2.json --returns samples/returns.csv --lots samples/lots.csv --as-of 2026-11-30
python -m unittest discover -s tests -t .
```

The `decide` demo exits with code 1 because the sample data has system decisions. Exit codes: `decide` 0 all lines decided by user rules, 1 at least one `SYS-` decision, 2 usage, rule file or CSV header error. `lint` 0 no error, 1 error, 2 file not readable. `diff` 0 no change, 1 changes, 2 error. `coverage` 0 (2 if the rule file is not readable or not sound).

Options for `decide`: `--out FILE` writes the decision CSV; `--format text|json|csv` sets what goes to stdout; `--explain RETURN_ID:LINE` prints the rule trace for one line (inside the JSON in `json` format, to stderr in `csv` format).

## Rule file format

```json
{"rule_set": "demo-returns", "version": "1.2",
 "vocab": {"reason": [...], "package": [...], "lot_status": [...], "item_class": [...]},
 "never_restock_when": {"lot_status_in": ["on_hold", "recalled"]},
 "rules": [
   {"id": "R-010", "note": "lot recalled", "when": {"lot_status_in": ["recalled"]}, "then": "QUARANTINE"},
   {"id": "DEFAULT", "note": "hold for review", "when": {}, "then": "QUARANTINE"}]}
```

- Condition keys: `reason_in`, `package_in`, `lot_status_in`, `item_class_in` (lists of values from `vocab`); `age_days` and `shelf_life_days` (`{"min": a, "max": b}`, inclusive, either side optional); `temp_controlled` (`true` or `false`).
- All conditions in one rule must hold (AND). A list condition holds when the value is in the list (OR).
- Rules run in file order. The first rule that matches decides. There is no expression language and no `eval`.
- `then` is `RESTOCK`, `REWORK`, `QUARANTINE`, or `SCRAP`.
- `DEFAULT` is required, must be last, and has an empty `when`.
- `decide`, `diff` and `coverage` refuse a file with an unknown key, a value outside `vocab`, a duplicate ID, or a bad `DEFAULT` (exit 2). Run `lint` to see the details.

Input files: `returns.csv` has `return_id,line,item,item_class,reason,package,lot,qty,unit_value,ship_date,received_date`. `lots.csv` has `lot,item,status,expiry_date`. Dates are `YYYY-MM-DD` only.

## Facts

- `age_days` = `received_date` - `ship_date`, in days.
- `shelf_life_days` = lot `expiry_date` - `--as-of` date, in days. It is negative after expiry.
- `temp_controlled` = `item_class == "temp_controlled"`.
- `lot_status` comes from `lots.csv`, joined on `lot` and `item`.

## System decisions and the restock guard

The tool checks these before it matches any rule. The disposition is always `QUARANTINE`.

| Code | When |
|---|---|
| `SYS-NOLOT` | The lot and item pair is not in `lots.csv`. |
| `SYS-BADDATA` | A date is bad or missing, `received_date` is before `ship_date`, `qty` is not a positive integer, `unit_value` is not a number, a value is not in `vocab`, or the same `return_id` and `line` appears twice (the second one). |
| `SYS-GUARD` | The matched rule says `RESTOCK` but the lot status is in `never_restock_when`. `facts` holds `blocked_rule=R-xxx`. |

No rule can override the guard. No error path decides `RESTOCK`.

## Lint

| Code | Level | Meaning |
|---|---|---|
| RUL001 | error | Unknown key in a rule or condition, or a value not in `vocab`. |
| RUL002 | error | Duplicate rule ID. |
| RUL003 | error | No `DEFAULT`, `DEFAULT` not last, or `DEFAULT` has conditions. |
| RUL004 | warning | Rule B is shadowed by an earlier rule A. |
| RUL005 | error | A `RESTOCK` rule can match a lot status in `never_restock_when`. |
| RUL006 | warning | Range with `min > max`, or a rule that can never match. |
| RUL007 | info | A reason, package and lot status combination reaches only `DEFAULT` (first 20, then a count). |

If RUL001 finds a problem, `lint` skips RUL004 to RUL007 because the checks need a sound file. `samples/rules_bad.json` plants RUL002, RUL003, RUL004 and RUL005.

## Decision record fields

`return_id,line,item,lot,disposition,rule_id,rule_set,rule_version,rules_sha256,age_days,shelf_life_days,facts,qty,value`

`rules_sha256` is the SHA-256 of the rule file bytes, so a decision ties to one rule file. `facts` is a sorted `key=value;...` text of the facts the matched rule tested. `value` is `qty x unit_value`, 2 places, with `decimal.Decimal`. Summary totals add the 2-place line values.

## Sample output

```
RET-0005:1  DEMO-1002  QUARANTINE  rule R-040 (lot on hold)  value 289.00
RET-0005:2  DEMO-1002  RESTOCK  rule R-060 (sealed, recent, long life, restock)  value 181.93
RET-0008:1  DEMO-1004  QUARANTINE  rule SYS-NOLOT (lot and item not in lots file)  value 325.98
...
RESTOCK 11  value 7700.87
REWORK 3  value 680.00
QUARANTINE 26  value 20931.39
SCRAP 20  value 19900.15
system decisions: SYS-NOLOT 1, SYS-BADDATA 2
rule set demo-returns  version 1.2  sha256 de3be875af6f87ab97c373f3869579da2c4706703cf9d80b4eaab56677219dd6
by rule:
  R-010  2  value 2725.00
  ...
```

The hash changes if the rule file bytes change. A line ending change counts as a change, so the repository sets `eol=lf` in `.gitattributes`.

## Diff of two rule versions

`diff` decides both rule files on the same data and joins on `return_id,line`. It lists lines with a changed disposition, lines with the same disposition but a different rule, and counts per old to new disposition pair (changed lines only). For the samples, v2 raises the restock age limit from 30 to 45 days and adds one `REWORK` rule:

```
changed disposition: 8
  RET-0004:1  DEMO-1009  QUARANTINE -> RESTOCK  rule DEFAULT -> R-060
  RET-0006:1  DEMO-1010  QUARANTINE -> REWORK  rule DEFAULT -> R-065
  ...
disposition pairs:
  QUARANTINE -> RESTOCK  4
  QUARANTINE -> REWORK  4
```

## Design notes

- First match wins because it is easy to read and to explain. A reviewer reads the rules from the top and stops at the first match. `--explain` shows that walk.
- Bad data falls to `QUARANTINE`, never to `RESTOCK`. A wrong decision that holds stock costs a review. A wrong decision that restocks can put bad stock back on the shelf.
- The guard runs after rule matching, so a rule cannot turn it off. Lint also flags the rule (RUL005) so the rule author sees the problem before release.
- Output is deterministic: the same input gives the same bytes. CSV and JSON use LF line ends and sorted JSON keys.
- A traceable rule record can help a quality review. This tool does not claim to meet any regulation.

## Limits

- It applies your rules. It does not decide product safety or regulatory reportability.
- No inspection results or photos, credit amounts, carrier or RMA data, serial numbers, ERP or WMS connection, rule editor, or YAML and spreadsheet rule files.
- Shadow detection (RUL004) is a structural check: it finds a rule that lies inside an earlier rule. It does not find every unreachable rule.
- Coverage lists the reason, package and lot status combinations only. Other conditions show as text on each row.
- Dates are `YYYY-MM-DD` only (the ISO 8601 calendar date form).

All data is synthetic.
