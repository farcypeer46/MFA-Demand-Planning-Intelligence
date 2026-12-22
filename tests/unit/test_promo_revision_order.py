"""D20: records known in the same week are ordered by the exact known-from date, then the record id; the cached
extractor never calls a model."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from mfa.demand_forecasting.backtest import revision_order
from mfa.promo_reconciliation import governing_records, knowledge_order, reconcile


def _email(eid: str, sent: str, discount: float, action: str = "new") -> dict:
    return {
        "item_id": "I1",
        "state_id": "TX",
        "start_idx": 270,
        "end_idx": 270,
        "discount_pct": discount,
        "promo_type": "other",
        "action": action,
        "known_from_idx": 265,
        "known_from_date": sent,
        "source_email_id": eid,
        "split": "cycle",
        "extractor": "cached",
    }


# the later email id was sent EARLIER (the real C0036 / C0039 case): the later-sent record must win
EMAILS = pd.DataFrame([_email("C0039", "2016-02-20", 10.0), _email("C0036", "2016-02-23", 25.0)])


def test_knowledge_order_uses_the_date_inside_the_week():
    out = knowledge_order(EMAILS, "source_email_id")
    assert out["source_email_id"].tolist() == ["C0039", "C0036"]


def test_same_day_records_fall_back_to_the_source_id():
    same = pd.DataFrame([_email("C0002", "2016-02-20", 10.0), _email("C0001", "2016-02-20", 25.0)])
    assert knowledge_order(same, "source_email_id")["source_email_id"].tolist() == ["C0001", "C0002"]


def test_revision_order_and_governing_record_pick_the_later_sent_email():
    ev = EMAILS.assign(source="email", source_id=EMAILS["source_email_id"])
    ev["record_id"] = "email:" + ev["source_email_id"] + ":TX:270:new"
    assert revision_order(ev)["source_email_id"].tolist() == ["C0039", "C0036"]
    gov = governing_records(ev, T=265, targets=[270])
    assert gov[("I1", "TX", 270)].discount_pct == 25.0
    # an origin before the records were known sees neither (later revisions never reach earlier origins)
    assert governing_records(ev, T=263, targets=[270]) == {}


def test_reconcile_processes_emails_in_known_order():
    cal = pd.DataFrame(
        columns=[
            "item_id", "state_id", "start_idx", "end_idx", "discount_pct", "promo_type", "action",
            "known_from_idx", "known_from_date", "source", "source_id", "retailer",
        ]
    )  # fmt: skip
    events, _ = reconcile(cal, EMAILS.iloc[::-1].reset_index(drop=True), 2, 1.0)
    em = events[events["source"] == "email"]
    assert em["source_email_id"].tolist() == ["C0039", "C0036"]
    assert np.isfinite(em["discount_pct"]).all()


def test_cached_extractor_refuses_to_call_a_model(tmp_path, monkeypatch):
    from mfa import promo_intake
    from mfa.config import load_config

    cfg = load_config(root=tmp_path)
    split_dir = cfg.path("signals") / "dev"
    split_dir.mkdir(parents=True)
    (split_dir / "emails.jsonl").write_text(
        '{"email_id": "D0001", "sent_date": "2015-01-03", "subject": "s", "body": "b", "label": "x"}\n'
    )
    (split_dir / "answer_key.jsonl").write_text("")
    monkeypatch.setattr(
        promo_intake, "_load_tables", lambda c: (_ for _ in ()).throw(AssertionError("no model"))
    )
    with pytest.raises(RuntimeError, match="refusing to call a model"):
        promo_intake.extract_inbox(cfg, "dev", "cached")
