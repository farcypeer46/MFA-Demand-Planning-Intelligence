"""Deterministic verification of a model-written explanation against the findings it was given.

The model writes numbers only as placeholders ({F3}); code renders them. These checks reject a draft that:
- cites a finding id that does not exist,
- writes a number that appears nowhere in the verified material,
- names a product, store or region outside the answer's scope,
- brings in another dataset,
- states a direction opposite to the finding,
- claims inventory, profit, margin, lost revenue/sales, an approval or an action taken,
- recommends a forecast change when the evidence was judged insufficient,
- asserts a cause as confirmed.
A failed draft is withheld; the verified findings are shown instead.
"""

from __future__ import annotations

import re

from copilot.data import M5_ITEM_RE, M5_REGIONS, RECORD_ID_RE
from copilot.schemas import Check, ExplanationDraft, Finding, ToolResult, VerificationReport

PLACEHOLDER = re.compile(r"\{(F\d{1,3})\}")
NUMBER = re.compile(r"(?<![A-Za-z_])[-+]?\$?\d[\d,]*(?:\.\d+)?%?")
FRN_ID = re.compile(r"\b(?:product|store)_\d+\b", re.I)
DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
NEGATION = re.compile(r"\b(no|not|never|none|nothing|nobody|no one|cannot|can't|isn't|aren't|wasn't|weren't|hasn't|haven't|doesn't|don't|"
                      r"didn't|without|unavailable|lacks?|missing|neither|nor)\b", re.I)
CLAUSE_BREAK = re.compile(r"[,;:()]|\band\b|\bbut\b|\bhowever\b|\bwhile\b|\bwhereas\b", re.I)
NEG_LOOKBACK = 60  # characters of the same clause before a phrase in which a negation counts

# Figure-to-metric binding: metric words a planner sentence uses, and the finding's primary metric (label, in priority order)
METRIC_WORDS: dict[str, re.Pattern[str]] = {
    "fva": re.compile(r"\b(value added|fva|improv\w*|gap|better than|worse than)\b", re.I),
    "share": re.compile(r"\b(share|contribution|contributes?|of the total)\b", re.I),
    "exposure": re.compile(r"\$|\b(exposure|dollar|value proxy)\b", re.I),
    "accuracy": re.compile(r"\baccura(cy|te)\b", re.I),
    "error": re.compile(r"\b(wape|mape|error|errors|miss|missed)\b", re.I),
    "bias": re.compile(r"\b(bias|biased|over-?forecast\w*|under-?forecast\w*)\b", re.I),
    "coverage": re.compile(r"\b(coverage|covered|interval|p10|p90)\b", re.I),
    "deviation": re.compile(r"\b(deviation|deviat\w*|versus|vs\.?|gap|difference|above|below|against|over|under|higher|lower|change[ds]?)\b", re.I),
    "priority": re.compile(r"\b(priority|rank\w*)\b", re.I),
    "count": re.compile(r"\b(exceptions?|items?|products?|series|product-regions|decisions?|approvals?|weeks|cases)\b", re.I),
    "sales": re.compile(r"\b(sales|sold|sell|actual|actuals|demand)\b", re.I),
    "forecast": re.compile(r"\b(forecasts?|forecasted|plan|planned)\b", re.I),
}
LABEL_PRIORITY = ["fva", "share", "exposure", "accuracy", "error", "bias", "coverage", "deviation", "priority", "count", "sales", "forecast"]
FORECAST_FAMILY = {"error", "bias", "accuracy", "coverage", "fva"}  # "the forecast's error/bias/accuracy"
FORBIDDEN = [
    ("inventory", re.compile(r"\b(inventory (position|level)s?|on[- ]hand|stock on hand|units in stock)\b", re.I)),
    ("profit_margin", re.compile(r"\b(profit|margin)s?\b", re.I)),
    ("lost_revenue", re.compile(r"\b(lost|losing|lose) (revenue|sales|money|income)\b|\brevenue (was|is) lost\b", re.I)),
    ("action_taken", re.compile(r"\b(i|we) (have )?(approved|changed|adjusted|updated|published|placed|submitted|applied)\b|\b(has|have) been (approved|published|applied)\b", re.I)),
]
CAUSAL = re.compile(r"\b(was|is|were) caused by\b|\bthe (root )?cause (is|was)\b|\bdefinitely due to\b|\bconfirms? that .* caused\b", re.I)
# "the cause is not established / unknown" states the opposite of a confirmed cause. Only these exact endings are exempt:
# "the cause is not a promotion" or "the cause is not established, but the cause was a stockout" still fail.
CAUSE_NOT_ESTABLISHED = re.compile(r"\bthe (root )?cause (is|was) (still )?(not (yet )?(established|known|confirmed|determined|identified|clear)|unknown|unclear|undetermined|unconfirmed)\b", re.I)
CHANGE_REC = re.compile(r"\b(you should|i recommend|we recommend|i suggest|we suggest|recommend(ed)?|it is advisable to)\s+(that\s+)?(you\s+|we\s+|the planner\s+)?(should\s+)?(adjust|increase|decrease|raise|lower|change|revise|cut)\b", re.I)


def _norm_num(tok: str) -> str:
    t = tok.replace(",", "").replace("$", "").replace("%", "").lstrip("+")
    try:
        x = float(t)
    except ValueError:
        return t
    return f"{abs(x):.4f}".rstrip("0").rstrip(".")


def allowed_numbers(findings: list[Finding], results: list[ToolResult], question: str) -> set[str]:
    texts = [question]
    for f in findings:
        texts += [f.label, f.display, f.period or "", f.scope]
    for r in results:
        texts += [r.summary, r.scope_note, *r.missing, r.recommendation or ""]
        for row in r.table:
            texts += list(row.values())
    out: set[str] = set()
    for t in texts:
        t2 = DATE.sub(lambda m: " " + m.group(0).replace("-", " ") + " ", t)
        for tok in NUMBER.findall(t2):
            out.add(_norm_num(tok))
    return out


def _strip_ids(text: str) -> str:
    text = PLACEHOLDER.sub(" ", text)
    text = RECORD_ID_RE.sub(" ", text)
    text = M5_ITEM_RE.sub(" ", text)
    text = FRN_ID.sub(" ", text)
    return DATE.sub(lambda m: " " + m.group(0).replace("-", " ") + " ", text)


def draft_texts(d: ExplanationDraft) -> list[str]:
    return [d.direct_answer, d.interpretation, d.suggested_follow_up, *[o.text for o in d.key_observations], *d.uncertainty, *d.next_questions]


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?;])\s+", text) if s.strip()]


def negated(text: str, start: int, end: int) -> bool:
    """A negation in the same clause shortly before the phrase (or inside it). Stricter than a sentence-wide test."""
    before = text[max(0, start - NEG_LOOKBACK): start]
    parts = CLAUSE_BREAK.split(before)
    clause = parts[-1] if parts else before
    return bool(NEGATION.search(clause) or NEGATION.search(text[start:end]))


def _first_unnegated(pat: re.Pattern[str], text: str, skip: set[str] | None = None) -> re.Match[str] | None:
    for m in pat.finditer(text):
        if skip and m.group(0).lower() in skip:
            continue
        if not negated(text, m.start(), m.end()):
            return m
    return None


# ---- figure-to-metric binding -----------------------------------------------------------------------------------


WINDOW_QUALIFIER = re.compile(r",?\s*(over\s+)?\d+\s+weeks?\b", re.I)  # "Total forecast, 2 weeks" -> "Total forecast"
# "over 4 weeks": a plain number followed by a time unit is a duration qualifier, not a figure. It is left out of the binding
# windows (its value is still checked by numbers_match_evidence).
DURATION_AFTER = re.compile(r"\s*(weeks?|days?|months?|years?)\b", re.I)


def metric_classes(f: Finding) -> set[str]:
    """The measure(s) a finding shows. A single value has one (the first in LABEL_PRIORITY); a composite display such as
    'actual 340 units vs forecast 265 units (+28%)' carries every measure its label names."""
    label = WINDOW_QUALIFIER.sub("", f.label)
    found = [k for k in LABEL_PRIORITY if METRIC_WORDS[k].search(label)]
    if not found:
        return set()
    composite = len(NUMBER.findall(_strip_ids(f.display))) > 1
    classes = set(found) if composite else {found[0]}
    if re.match(r"#\d+\b", f.label):  # a ranked entry ("#1 HOBBIES_1_354 TX: actual vs forecast"): rank words describe it
        classes.add("priority")
    return classes


def _scope_parts(f: Finding) -> tuple[str | None, str | None]:
    """(product, location) a finding is about, from its scope 'DATASET · product · location' or 'DATASET · CA'."""
    parts = [p.strip() for p in f.scope.split("·")]
    prod = next((p for p in parts if M5_ITEM_RE.fullmatch(p) or re.fullmatch(r"product_\d+", p, re.I)), None)
    loc = next((p for p in parts if p in M5_REGIONS or re.fullmatch(r"store_\d+", p, re.I)), None)
    return prod, loc


def _period_range(period: str | None) -> tuple[str, str] | None:
    ds = DATE.findall(period or "")
    return (min(ds), max(ds)) if ds else None


def _window_entities(w: str) -> tuple[set[str], set[str]]:
    prods = {m.upper() for m in M5_ITEM_RE.findall(w)} | {m.lower() for m in re.findall(r"\bproduct_\d+\b", w, re.I)}
    locs = {c for c, n in M5_REGIONS.items() if re.search(rf"\b{n}\b", w, re.I) or re.search(rf"\b{c}\b", w)}
    locs |= {m.lower() for m in re.findall(r"\bstore_\d+\b", w, re.I)}
    return prods, locs


def binding_problem(f: Finding, window: str) -> str | None:
    """Why the words before a figure contradict the finding it shows, or None when they agree (or say nothing)."""
    classes = metric_classes(f)
    present = {k for k, pat in METRIC_WORDS.items() if pat.search(window)}
    if classes and present and not (classes & present):
        ok = (("forecast" in present and classes & FORECAST_FAMILY)
              or ("deviation" in classes and {"sales", "forecast"} <= present))
        if not ok:
            return f"{f.fid} ({f.label}) is described as {', '.join(sorted(present))}"
    prods, locs = _window_entities(window)
    fprod, floc = _scope_parts(f)
    if prods and fprod and {p.lower() for p in prods} != {fprod.lower()}:
        return f"{f.fid} belongs to {fprod}, not {', '.join(sorted(prods))}"
    if locs and {x.lower() for x in locs} != {(floc or "").lower()}:
        return f"{f.fid} covers {floc or 'all locations'}, not {', '.join(sorted(locs))}"
    rng = _period_range(f.period)
    for d in DATE.findall(window):
        if rng and not (rng[0] <= d <= rng[1]):
            return f"{f.fid} is for {f.period}, not {d}"
    lab = f.label.lower()
    if re.search(r"\bprevious (period|weeks?)\b", window, re.I) and lab.startswith("current period"):
        return f"{f.fid} is the current period"
    if re.search(r"\b(current|latest|this) (period|weeks?)\b", window, re.I) and lab.startswith("previous period"):
        return f"{f.fid} is the previous period"
    return None


def _number_findings(tok: str, findings: list[Finding]) -> list[Finding]:
    n = _norm_num(tok)
    return [f for f in findings if n in {_norm_num(x) for x in NUMBER.findall(_strip_ids(f.display))}]


def _blank(m: re.Match[str]) -> str:
    """Replace a match with the same number of '#' (keeps positions aligned)."""
    return "#" * len(m.group(0))


def binding_problems(text: str, findings: list[Finding]) -> list[str]:
    """Check every figure in each sentence against the words since the previous figure (same sentence)."""
    by = {f.fid: f for f in findings}
    out: list[str] = []
    for sent in _sentences(text):
        masked = DATE.sub(_blank, M5_ITEM_RE.sub(_blank, FRN_ID.sub(_blank, sent)))
        figs: list[tuple[int, int, list[Finding]]] = []
        for m in PLACEHOLDER.finditer(sent):
            if m.group(1) in by:
                figs.append((m.start(), m.end(), [by[m.group(1)]]))
        for m in NUMBER.finditer(PLACEHOLDER.sub(_blank, masked)):
            if not m.group(0).startswith("$") and not m.group(0).endswith("%") and DURATION_AFTER.match(sent, m.end()):
                continue
            cands = _number_findings(m.group(0), findings)
            if cands:
                figs.append((m.start(), m.end(), cands))
        figs.sort(key=lambda t: t[0])
        prev = 0
        for i, (a, b, cands) in enumerate(figs):
            window = sent[prev:a]
            nxt = figs[i + 1][0] if i + 1 < len(figs) else len(sent)
            after = CLAUSE_BREAK.split(sent[b:nxt])[0]  # words after the figure, within its own clause only
            probs = [binding_problem(f, window) for f in cands]
            if all(probs) and all(binding_problem(f, window + " " + after) for f in cands):
                out.append(probs[0] or "")
            prev = b
    return out


def verify(draft: ExplanationDraft, findings: list[Finding], results: list[ToolResult], *, dataset: str, product: str | None,
           location: str | None, question: str) -> VerificationReport:
    checks: list[Check] = []
    ids = {f.fid for f in findings}
    texts = draft_texts(draft)
    joined = "\n".join(texts)

    # 1. evidence references exist
    cited = set(PLACEHOLDER.findall(joined)) | {i for o in draft.key_observations for i in o.finding_ids}
    bad = sorted(cited - ids)
    checks.append(Check(name="evidence_references_exist", passed=not bad, detail=f"unknown ids: {', '.join(bad)}" if bad else ""))

    # 2. observations cite evidence
    uncited = [o.text[:60] for o in draft.key_observations if not o.finding_ids and not PLACEHOLDER.search(o.text)]
    checks.append(Check(name="observations_cite_evidence", passed=not uncited, detail="; ".join(uncited)))

    # 3. numbers: only placeholders or numbers present in verified material
    allowed = allowed_numbers(findings, results, question)
    free = []
    for t in texts:
        for tok in NUMBER.findall(_strip_ids(t)):
            if _norm_num(tok) not in allowed:
                free.append(tok)
    checks.append(Check(name="numbers_match_evidence", passed=not free, detail=f"unverified numbers: {', '.join(free[:5])}" if free else ""))

    # 4. entity scope: products/stores/regions named must be within the answer's scope or findings
    scope_text = " ".join([f.scope + " " + f.label for f in findings] + [" ".join(row.values()) for r in results for row in r.table])
    allowed_products = {m.upper() for m in M5_ITEM_RE.findall(scope_text)} | ({product} if product else set())
    allowed_frn = {m.lower() for m in FRN_ID.findall(scope_text)} | ({product.lower()} if product else set()) | ({location.lower()} if location else set())
    named_products = {m.upper() for m in M5_ITEM_RE.findall(joined)}
    named_frn = {m.lower() for m in FRN_ID.findall(joined)}
    out_products = sorted((named_products - allowed_products) | (named_frn - allowed_frn))
    regions_in_scope = {r for r in M5_REGIONS if re.search(rf"\b{r}\b", scope_text)} | ({location} if location in M5_REGIONS else set())
    named_regions = {code for code, name in M5_REGIONS.items() if re.search(rf"\b{name}\b", joined, re.I) or re.search(rf"\b{code}\b", joined)}
    out_regions = sorted(named_regions - regions_in_scope)
    checks.append(Check(name="entity_scope", passed=not out_products and not out_regions,
                        detail=", ".join(out_products + out_regions)))

    # 5. dataset isolation
    leak = ""
    if dataset == "M5" and (named_frn or re.search(r"FreshRetailNet|out-of-stock share|benchmark store", joined, re.I)):
        leak = "FreshRetailNet content in an M5 answer"
    if dataset == "FRN" and (named_products or "$" in joined or re.search(r"\b(California|Texas|Wisconsin)\b", joined)):
        leak = "M5 content or money values in a FreshRetailNet answer"
    if dataset != "SYNTHETIC_APPROVALS" and re.search(r"\bsynthetic approv", joined, re.I):
        leak = "synthetic approvals mixed into a real-data answer"
    checks.append(Check(name="dataset_isolation", passed=not leak, detail=leak))

    # 6. direction consistency for sales vs forecast
    dir_bad = ""
    dev = next((f for f in findings if f.value is not None and re.search(r"sales vs forecast|actual vs forecast|Deviation \(actual", f.label)), None)
    if dev is not None and dev.value:
        above = dev.value > 0
        wrong = re.compile(r"sales (were|was|came in|ran)? ?(below|under|lower than|short of) (the )?forecast|over-?forecast" if above else
                           r"sales (were|was|came in|ran)? ?(above|over|higher than|exceeded) (the )?forecast|under-?forecast", re.I)
        for s in _sentences(joined):
            if "bias" not in s.lower() and _first_unnegated(wrong, s):
                dir_bad = s[:80]
                break
    checks.append(Check(name="direction_consistency", passed=not dir_bad, detail=dir_bad))

    # 7. forbidden claims (unless clearly negated, or restating a gap the data itself lists as missing)
    gaps = " ".join(m.lower() for r in results for m in r.missing)
    hits: list[str] = []
    for name, pat in FORBIDDEN:
        for s in _sentences(joined):
            if _first_unnegated(pat, s, skip={g for g in (m.group(0).lower() for m in pat.finditer(s)) if g in gaps}):
                hits.append(name)
                break
    checks.append(Check(name="no_unsupported_business_claims", passed=not hits, detail=", ".join(hits)))

    # 7b. a figure placed where a date belongs ("week starting {F2}") is mislabelled: findings never hold dates
    misplaced = re.findall(r"\b(?:week of|starting|beginning|ending|week from|dated)\s+\{(F\d+)\}", joined, re.I)
    # live demo check 2026-12-22: "On {F1} period week, actual sales were ..." (a sales figure used as the date)
    misplaced += re.findall(r"(?:^|[.!?;|]\s+)On\s+\{(F\d+)\}", joined)
    misplaced += re.findall(r"\{(F\d+)\}\s+(?:period|week)\b(?![-\w])", joined, re.I)
    checks.append(Check(name="figures_in_context", passed=not misplaced, detail=", ".join(misplaced)))

    # 7c. figure-to-metric binding: each figure agrees with the metric, product, location and period it is presented under
    bind = [p for t in texts for p in binding_problems(t, findings)]
    checks.append(Check(name="figures_bound_to_metric", passed=not bind, detail="; ".join(bind[:3])))

    # 8. causal assertions
    causal = [s[:80] for s in _sentences(joined) if _first_unnegated(CAUSAL, CAUSE_NOT_ESTABLISHED.sub(" ", s))]
    checks.append(Check(name="no_confirmed_cause_claims", passed=not causal, detail="; ".join(causal[:2])))

    # 9. recommendation compatibility
    insufficient = any(r.evidence_sufficient is False for r in results)
    rec_bad = [s[:80] for s in _sentences(joined) if _first_unnegated(CHANGE_REC, s)] if insufficient else []
    checks.append(Check(name="recommendation_compatible", passed=not rec_bad, detail="; ".join(rec_bad[:2])))

    return VerificationReport(passed=all(c.passed for c in checks), checks=checks)


def render(text: str, findings: list[Finding]) -> str:
    by = {f.fid: f.display for f in findings}
    return PLACEHOLDER.sub(lambda m: by.get(m.group(1), m.group(0)), text)
