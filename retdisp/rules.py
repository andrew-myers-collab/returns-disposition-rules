"""Load, validate and match disposition rules. No eval, no expression language."""
import hashlib
import json
from collections import namedtuple

DISPOSITIONS = ("RESTOCK", "REWORK", "QUARANTINE", "SCRAP")
# condition key -> vocab name (list conditions)
LIST_VOCAB = {
    "reason_in": "reason",
    "package_in": "package",
    "lot_status_in": "lot_status",
    "item_class_in": "item_class",
}
RANGE_KEYS = ("age_days", "shelf_life_days")
COND_KEYS = tuple(LIST_VOCAB) + RANGE_KEYS + ("temp_controlled",)
# condition key -> fact name
FACT_OF = {k: v for k, v in LIST_VOCAB.items()}
FACT_OF.update({"age_days": "age_days", "shelf_life_days": "shelf_life_days",
                "temp_controlled": "temp_controlled"})
RULE_KEYS = ("id", "note", "when", "then")
VOCAB_NAMES = ("reason", "package", "lot_status", "item_class")

Finding = namedtuple("Finding", "code severity rule_id message")


class RuleFileError(Exception):
    """The rule file cannot be read or has a wrong shape."""


class RuleSet:
    def __init__(self, path, raw, data):
        self.path = path
        self.sha256 = hashlib.sha256(raw).hexdigest()
        self.data = data
        self.name = str(data["rule_set"])
        self.version = str(data["version"])
        self.vocab = data["vocab"]
        self.rules = data["rules"]
        self.guard_status = list(data.get("never_restock_when", {}).get("lot_status_in", []))


def _shape(data):
    """Check the minimum shape. Raise RuleFileError on a wrong shape."""
    if not isinstance(data, dict):
        raise RuleFileError("rule file must be a JSON object")
    for key in ("rule_set", "version"):
        if not isinstance(data.get(key), str):
            raise RuleFileError("rule file needs a text value for '%s'" % key)
    vocab = data.get("vocab")
    if not isinstance(vocab, dict):
        raise RuleFileError("rule file needs a 'vocab' object")
    for name in VOCAB_NAMES:
        v = vocab.get(name)
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            raise RuleFileError("vocab.%s must be a list of text values" % name)
    if "never_restock_when" in data and not isinstance(data["never_restock_when"], dict):
        raise RuleFileError("'never_restock_when' must be an object")
    rules = data.get("rules")
    if not isinstance(rules, list) or not rules:
        raise RuleFileError("rule file needs a non-empty 'rules' list")
    for i, r in enumerate(rules, 1):
        if not isinstance(r, dict):
            raise RuleFileError("rule %d must be an object" % i)
        if not isinstance(r.get("id"), str) or not r["id"]:
            raise RuleFileError("rule %d needs a text 'id'" % i)
        if not isinstance(r.get("when"), dict):
            raise RuleFileError("rule %s needs a 'when' object" % r["id"])
        if "then" not in r:
            raise RuleFileError("rule %s needs a 'then' value" % r["id"])


def _is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _check_condition(key, val, vocab):
    """Return a list of RUL001 messages for one condition."""
    if key not in COND_KEYS:
        return ["unknown condition key '%s'" % key]
    if key in LIST_VOCAB:
        if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
            return ["%s must be a list of text values" % key]
        allowed = vocab[LIST_VOCAB[key]]
        return ["%s value '%s' is not in vocab" % (key, x) for x in val if x not in allowed]
    if key == "temp_controlled":
        return [] if isinstance(val, bool) else ["temp_controlled must be true or false"]
    if not isinstance(val, dict):
        return ["%s must be an object with min and max" % key]
    out = ["%s has unknown key '%s'" % (key, k) for k in val if k not in ("min", "max")]
    out += ["%s.%s must be an integer" % (key, k) for k in ("min", "max")
            if k in val and not _is_int(val[k])]
    return out


def validate(data):
    """Return RUL001, RUL002 and RUL003 findings. Data must pass _shape."""
    out = []
    vocab = data["vocab"]
    rules = data["rules"]
    guard = data.get("never_restock_when", {})
    for k, v in guard.items():
        if k != "lot_status_in":
            out.append(Finding("RUL001", "error", "never_restock_when", "unknown key '%s'" % k))
        else:
            for m in _check_condition(k, v, vocab):
                out.append(Finding("RUL001", "error", "never_restock_when", m))
    seen = set()
    for r in rules:
        rid = r["id"]
        for k in r:
            if k not in RULE_KEYS:
                out.append(Finding("RUL001", "error", rid, "unknown rule key '%s'" % k))
        if r["then"] not in DISPOSITIONS:
            out.append(Finding("RUL001", "error", rid, "'then' value %r is not a disposition" % (r["then"],)))
        for k, v in r["when"].items():
            for m in _check_condition(k, v, vocab):
                out.append(Finding("RUL001", "error", rid, m))
        if rid in seen:
            out.append(Finding("RUL002", "error", rid, "duplicate rule ID %s" % rid))
        seen.add(rid)
    default = [i for i, r in enumerate(rules) if r["id"] == "DEFAULT"]
    if not default:
        out.append(Finding("RUL003", "error", "", "no DEFAULT rule"))
    else:
        if default[-1] != len(rules) - 1:
            out.append(Finding("RUL003", "error", "DEFAULT", "DEFAULT is not the last rule"))
        if any(rules[i]["when"] for i in default):
            out.append(Finding("RUL003", "error", "DEFAULT", "DEFAULT has conditions"))
    return out


def load(path, strict=True):
    """Read a rule file. Strict mode also rejects RUL001 to RUL003 problems."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
        data = json.loads(raw.decode("utf-8-sig"))
    except OSError as e:
        raise RuleFileError("cannot read rule file %s: %s" % (path, e.strerror or e))
    except ValueError as e:
        raise RuleFileError("rule file %s is not valid JSON: %s" % (path, e))
    _shape(data)
    if strict:
        problems = [f for f in validate(data) if f.code in ("RUL001", "RUL002", "RUL003")]
        if problems:
            p = problems[0]
            raise RuleFileError("rule file %s fails %s: %s (run lint)" % (path, p.code, p.message))
    return RuleSet(path, raw, data)


def holds(key, val, facts):
    """True when one condition holds for the facts."""
    x = facts[FACT_OF[key]]
    if key in LIST_VOCAB:
        return x in val
    if key == "temp_controlled":
        return x == val
    return ("min" not in val or x >= val["min"]) and ("max" not in val or x <= val["max"])


def first_failure(when, facts):
    """Return (condition key, fact value) of the first failed condition, or None."""
    for key, val in when.items():
        if not holds(key, val, facts):
            return key, facts[FACT_OF[key]]
    return None


def match(rules, facts):
    """Return the first rule whose conditions all hold, or None."""
    for r in rules:
        if first_failure(r["when"], facts) is None:
            return r
    return None


def range_problems(when):
    """Return messages for ranges with min > max (or an age limit below zero)."""
    out = []
    for key in RANGE_KEYS:
        v = when.get(key)
        if isinstance(v, dict) and "min" in v and "max" in v and v["min"] > v["max"]:
            out.append("%s min %s is greater than max %s" % (key, v["min"], v["max"]))
    return out


def never_matches(when):
    """Return a reason text when the conditions can never hold, else None."""
    if range_problems(when):
        return range_problems(when)[0]
    for key in LIST_VOCAB:
        if key in when and not when[key]:
            return "%s is an empty list" % key
    age = when.get("age_days")
    if isinstance(age, dict) and "max" in age and age["max"] < 0:
        return "age_days max is below zero"
    classes = when.get("item_class_in")
    if when.get("temp_controlled") is True and classes is not None and "temp_controlled" not in classes:
        return "temp_controlled is true but item_class_in excludes temp_controlled"
    if when.get("temp_controlled") is False and classes and all(c == "temp_controlled" for c in classes):
        return "temp_controlled is false but item_class_in has only temp_controlled"
    return None


def facts_tested(when, facts):
    """Return the sorted key=value text of the facts a rule tested."""
    parts = []
    for key in when:
        name = FACT_OF[key]
        v = facts[name]
        parts.append("%s=%s" % (name, str(v).lower() if isinstance(v, bool) else v))
    return ";".join(sorted(parts))
