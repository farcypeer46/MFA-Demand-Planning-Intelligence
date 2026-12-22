"""Copilot orchestration: interpret → validate → run deterministic tools → explain (live AI) → verify → respond.

Python decides the flow; the model only fills QuerySpec and ExplanationDraft. Every number shown comes from a tool.
When live AI is off, fails or is over budget, the same tools answer deterministically and the answer says so.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any

from copilot import nlu
from copilot.config import CopilotConfig
from copilot.data import DataContext, normalize_region
from copilot.providers.base import PLAIN_REASON, ProviderUnavailable
from copilot.resolve import Plan, Stop, resolve
from copilot.schemas import (
    CopilotResponse,
    ExplanationDraft,
    Finding,
    Intent,
    QuerySpec,
    ScenarioType,
    ToolResult,
    UnsupportedReason,
    VerificationReport,
)
from copilot.state import Session
from copilot.tools.analytics import ToolInput, run_tool
from copilot.tools.scenario import simulate_forecast_change
from copilot.verification.checks import render, verify

MAX_QUESTION_CHARS = 500
MAX_FINDINGS_TO_MODEL = 30
EXPLAIN_PROMPT = "explain_v1.md"
PROMPT_VERSIONS = {"interpret": nlu.INTERPRET_PROMPT, "explain": EXPLAIN_PROMPT}

UNSUPPORTED_TEXT = {
    UnsupportedReason.inventory: ("The planning data has no inventory records, so I cannot give an inventory position.",
                                  ["What happened to sales this week?", "What information is missing?"]),
    UnsupportedReason.profit_or_margin: ("Product costs and margins are not in the data, so profit cannot be calculated. Dollar figures in this "
                                         "workspace are a retail value proxy used only to rank exceptions.",
                                         ["Increase the forecast by 10%", "Why was this product flagged?"]),
    UnsupportedReason.lost_revenue: ("Lost revenue cannot be measured here: there is no record of unmet demand, and dollar figures are a ranking "
                                     "proxy, not losses.", ["What happened to sales this week?", "Which products have the largest forecast deviations?"]),
    UnsupportedReason.operational_action: ("I cannot place orders or change any system. I only read the planning data; the planner acts in the "
                                           "planning tools.", ["What should the planner investigate next?", "What requires manager review?"]),
    UnsupportedReason.approval_action: ("I cannot approve or reject decisions. Approvals are made by named planners and managers in the Decision "
                                        "Center.", ["Which approvals are pending?", "What requires manager review?"]),
    UnsupportedReason.out_of_scope: ("That is outside what this planning data can answer.", ["How many products require attention?"]),
}
HELP_TEXT = ("I answer questions about the loaded planning data: what needs attention, why an exception was flagged, the evidence behind "
             "an investigation, forecast accuracy and bias, forecast revisions, missing information, and what-if scenarios on a forecast.")
HELP_QUESTIONS = ["How many products require attention?", "Show me the top 10 exceptions", "How accurate is our forecast?",
                  "Which region has the most listed exceptions?"]
RESET_RE = re.compile(r"^\s*(reset|clear|start over|new conversation|clear (the )?conversation)\s*[.!]?\s*$", re.I)


class Copilot:
    def __init__(self, data: DataContext, session: Session, provider: Any = None, cfg: CopilotConfig | None = None) -> None:
        self.data = data
        self.session = session
        self.provider = provider
        self.cfg = cfg or CopilotConfig.from_env()

    # ---- status ------------------------------------------------------------------------------------------------
    def live_reason(self) -> str | None:
        if self.provider is None:
            return "disabled"
        fn = getattr(self.provider, "availability", None)
        return fn() if fn else None

    def status(self) -> dict[str, Any]:
        reason = self.live_reason()
        return {"live": reason is None, "reason": PLAIN_REASON.get(reason or "", ""), "model": self.cfg.model if reason is None else None,
                "session_spend_usd": round(self.session.spend_usd, 6), "session_budget_usd": self.cfg.session_budget_usd,
                "context": self.session.context_label()}

    def set_context(self, dataset: str | None = None, product_id: str | None = None, location_id: str | None = None,
                    investigation_id: str | None = None) -> None:
        """Called by the host page with the case on screen. A different dataset clears the conversation's entities."""
        if dataset and dataset in self.data.datasets():
            self.session.switch_dataset(dataset)
        if product_id and dataset and product_id in self.data.products(dataset):
            if (product_id, location_id) != (self.session.product_id, self.session.region):
                self.session.scenario = None
            self.session.product_id, self.session.region = product_id, location_id
            e = self.data.exception_for(dataset, product_id, location_id)
            self.session.exception_id = e.exception_id if e else None
            self.session.investigation_id = investigation_id or (e.investigation_id if e else None)

    # ---- main entry ----------------------------------------------------------------------------------------------
    def ask(self, question: str) -> CopilotResponse:
        t0 = time.time()
        q = (question or "").strip()[:MAX_QUESTION_CHARS]
        cost0 = self.session.spend_usd
        if not q:
            return self._finish(CopilotResponse(question=q, kind="help", source="deterministic", direct_answer=HELP_TEXT,
                                                next_questions=HELP_QUESTIONS), t0, cost0)
        if RESET_RE.match(q):
            self.session.reset()
            return CopilotResponse(question=q, kind="reset", source="deterministic", direct_answer="Conversation cleared. Context and scenarios were reset.",
                                   next_questions=HELP_QUESTIONS)
        live_reason = self.live_reason()
        notice = ""
        spec, interpreted_by = None, "rules"
        rules_spec = nlu.interpret_rules(q, self.session)
        live_attempted = False
        if live_reason is None and rules_spec.intent != Intent.unsupported:  # rule-detected unsupported requests never reach the model
            live_attempted = True
            try:
                spec, res = nlu.interpret_live(q, self.session, self.data, self.provider)
                self._charge(res)
                interpreted_by = "live_ai"
                if spec.clarification_required and rules_spec.intent != Intent.help:
                    spec = spec.model_copy(update={"clarification_required": False, "clarification_question": None})
            except ProviderUnavailable as exc:
                live_reason = exc.reason
                notice = PLAIN_REASON.get(exc.reason, "") + " Answered by the built-in rules instead."
        if spec is None:
            spec = rules_spec
        spec = self._complete_clarification(q, spec)
        resp = self._answer(q, spec, live_reason)
        resp.interpreted_by = interpreted_by  # type: ignore[assignment]
        resp.live_attempted = live_attempted or resp.live_attempted
        if notice and not resp.notice:
            resp.notice = notice
        if live_reason is not None and resp.source == "deterministic" and resp.kind in ("answer", "scenario") and live_reason != "disabled":
            resp.source = "offline_fallback"
        return self._finish(resp, t0, cost0)

    def _complete_clarification(self, q: str, spec: QuerySpec) -> QuerySpec:
        """A short reply that only names an entity answers the pending clarification: keep the original question's intent."""
        pending = self.session.pending_spec
        self.session.pending_spec = None
        if pending is None or len(q.split()) > 7 or spec.intent not in (Intent.help, Intent.exception_details, Intent(pending.intent)):
            return spec
        upd = {k: getattr(spec, k) for k in ("product_id", "region", "store_id", "dataset", "start_period", "end_period") if getattr(spec, k)}
        return pending.model_copy(update=upd) if upd else spec

    def _finish(self, resp: CopilotResponse, t0: float, cost0: float) -> CopilotResponse:
        resp.latency_s = round(time.time() - t0, 3)
        resp.cost_usd = round(self.session.spend_usd - cost0, 6)
        resp.context_label = self.session.context_label()
        if resp.kind in ("answer", "scenario"):
            self.session.last_response = resp
        self.session.remember(resp)
        return resp

    def _charge(self, res: Any) -> None:
        self.session.spend_usd += float(getattr(res, "cost_usd", 0.0) or 0.0)
        self.session.calls += 1

    # ---- answering -----------------------------------------------------------------------------------------------
    def _answer(self, q: str, spec: QuerySpec, live_reason: str | None) -> CopilotResponse:
        if spec.clarification_required and spec.clarification_question:
            return CopilotResponse(question=q, kind="clarify", source="deterministic", direct_answer=spec.clarification_question, spec=spec)
        plan = resolve(spec, self.session, self.data)
        if isinstance(plan, Stop):
            kind = "clarify" if plan.kind == "clarify" else "not_found"
            self.session.pending_spec = spec if kind == "clarify" else None
            return CopilotResponse(question=q, kind=kind, source="deterministic", direct_answer=plan.message, next_questions=plan.suggestions, spec=spec)
        if plan.intent == Intent.unsupported:
            text, sugg = UNSUPPORTED_TEXT.get(spec.unsupported_reason or UnsupportedReason.out_of_scope, UNSUPPORTED_TEXT[UnsupportedReason.out_of_scope])
            return CopilotResponse(question=q, kind="unsupported", source="deterministic", direct_answer=text, next_questions=sugg, spec=spec,
                                   suggested_follow_up="Ask one of the supported questions below.")
        if plan.intent == Intent.help:
            return CopilotResponse(question=q, kind="help", source="deterministic", direct_answer=HELP_TEXT, next_questions=HELP_QUESTIONS, spec=spec)
        if plan.intent == Intent.explain_previous:
            return self._explain_previous(q, spec, live_reason)

        # Commit context (dataset switch clears entities first)
        self.session.switch_dataset(plan.dataset)
        if plan.product_id:
            if (plan.product_id, plan.location_id) != (self.session.product_id, self.session.region):
                self.session.investigation_id = None
            self.session.product_id, self.session.region = plan.product_id, plan.location_id
            e = self.data.exception_for(plan.dataset, plan.product_id, plan.location_id)
            self.session.exception_id = e.exception_id if e else None
            self.session.investigation_id = e.investigation_id if e else None
        if plan.start_period:
            self.session.start_period, self.session.end_period = plan.start_period, plan.end_period

        if plan.intent == Intent.scenario:
            return self._scenario(q, spec, plan)

        inp = ToolInput(dataset=plan.dataset, product_id=plan.product_id, location_id=plan.location_id, start_period=plan.start_period,
                        end_period=plan.end_period, limit=spec.limit or 10, comparison_target=spec.comparison_target, metric=spec.metric)
        if plan.intent in (Intent.planning_summary, Intent.error_contribution, Intent.approval_summary):
            inp = inp.model_copy(update={"product_id": None, "location_id": None})  # portfolio questions ignore the selected series
        elif plan.intent == Intent.top_exceptions:
            inp = inp.model_copy(update={"product_id": None, "location_id": normalize_region(spec.region) if spec.region else None})
        results = [run_tool(t, self.data, inp) for t in plan.tools]
        self.session.last_intent = plan.intent.value
        ok = [r for r in results if r.ok]
        findings = number_findings(results)
        if not ok:
            self.session.last_results = results
            return CopilotResponse(question=q, kind="answer", source="deterministic", spec=spec, tools=[r.tool for r in results],
                                   direct_answer=" ".join(dict.fromkeys(m for r in results for m in r.missing[:1])) or "No data answers this question.",
                                   missing_information=dedupe(m for r in results for m in r.missing))
        self.session.last_results = results
        base = deterministic_response(q, spec, results, findings)
        if live_reason is None:
            return self._live_explain(q, spec, plan.dataset, plan.product_id, plan.location_id, results, findings, base, simpler=spec.simpler)
        return base

    def _scenario(self, q: str, spec: QuerySpec, plan: Plan) -> CopilotResponse:
        st = spec.scenario_type or ScenarioType.compare
        r = simulate_forecast_change(self.data, self.session, plan.dataset, plan.product_id, plan.location_id, st, spec.scenario_value,
                                     plan.start_period)
        self.session.last_intent = Intent.scenario.value
        findings = number_findings([r])
        if not r.ok:
            return CopilotResponse(question=q, kind="answer", source="deterministic", direct_answer=" ".join(r.missing) or "The scenario could not be calculated.",
                                   tools=[r.tool], spec=spec)
        self.session.last_results = [r]
        return CopilotResponse(question=q, kind="scenario", source="deterministic", direct_answer=r.summary, evidence=findings, scenario=r.scenario,
                               scope_note=r.scope_note, tools=[r.tool], spec=spec,
                               next_questions=["Undo the previous scenario", "Restore the baseline", "Compare this scenario with the original forecast"])

    def _explain_previous(self, q: str, spec: QuerySpec, live_reason: str | None) -> CopilotResponse:
        results = [r for r in self.session.last_results if isinstance(r, ToolResult) and r.ok]
        if not results:
            return CopilotResponse(question=q, kind="clarify", source="deterministic", spec=spec,
                                   direct_answer="There is no previous answer to explain yet. Ask a question first.", next_questions=HELP_QUESTIONS)
        findings = number_findings(results)
        base = deterministic_response(q, spec, results, findings)
        prev = self.session.last_response
        if spec.requested_evidence and not spec.simpler:
            cited = prev.evidence if prev and prev.evidence else findings
            base.direct_answer = "The previous answer rests on these verified figures from the planning data:"
            base.evidence = cited
            base.observations = [f"{f.label}: {f.display}" + (f" ({f.period})" if f.period else "") for f in cited[:8]]
            return base
        if live_reason is None:
            r0 = results[0]
            return self._live_explain(q, spec, r0.dataset or "M5", r0.product_id, r0.location_id, results, findings, base, simpler=True)
        base.direct_answer = "In short: " + simplify(results[0].summary)
        return base

    # ---- live explanation with verification ----------------------------------------------------------------------
    def _live_explain(self, q: str, spec: QuerySpec, ds: str, product: str | None, loc: str | None, results: list[ToolResult],
                      findings: list[Finding], base: CopilotResponse, simpler: bool) -> CopilotResponse:
        payload = {
            "dataset": ds, "product_id": product, "location": loc, "simpler": simpler,
            "findings": [{"id": f.fid, "label": f.label, "value": f.display, "period": f.period, "scope": f.scope, "source": f.source,
                          "kind": f.kind} for f in findings[:MAX_FINDINGS_TO_MODEL]],
            "scope_notes": dedupe(r.scope_note for r in results if r.scope_note),
            "missing_information": dedupe(m for r in results for m in r.missing)[:8],
            "recommendation": next((r.recommendation for r in results if r.recommendation), None),
            "evidence_sufficient_for_change": next((r.evidence_sufficient for r in results if r.evidence_sufficient is not None), None),
            "recent_turns": self.session.history_for_prompt(3),
        }
        user = (f"<findings>\n{json.dumps(payload, ensure_ascii=False)}\n</findings>\n<planner_question>\n{q}\n</planner_question>\n"
                "Write the ExplanationDraft. Numbers only as {F#} placeholders.")
        system = nlu.load_prompt(EXPLAIN_PROMPT)
        report: VerificationReport | None = None
        for attempt in range(2):
            try:
                res = self.provider.parse(system=system, user=user, schema=ExplanationDraft, task="copilot_explain", session_spend=self.session.spend_usd)
            except ProviderUnavailable as exc:
                base.source = "offline_fallback"
                base.notice = PLAIN_REASON.get(exc.reason, "") + " Showing the verified figures without an AI-written explanation."
                base.live_attempted = True
                base.verification = report
                return base
            self._charge(res)
            draft = res.parsed
            report = verify(draft, findings, results, dataset=ds, product=product, location=loc, question=q)
            if report.passed:
                return self._render_live(q, spec, draft, findings, results, base, report, res.model)
            fails = "; ".join(f"{c.name}: {c.detail}" for c in report.failures())
            user += f"\n<previous_draft_rejected>\n{fails}\nRewrite the draft so it follows every rule.\n</previous_draft_rejected>"
        base.source = "live_ai_withheld"
        base.live_attempted = True
        base.verification = report
        base.withheld_draft = " | ".join(t for t in (draft.direct_answer, *[o.text for o in draft.key_observations], draft.interpretation) if t)[:1500]
        base.notice = ("The AI-written explanation was withheld because it did not pass the evidence checks. The verified figures below "
                       "come straight from the planning data.")
        return base

    def _render_live(self, q: str, spec: QuerySpec, d: ExplanationDraft, findings: list[Finding], results: list[ToolResult],
                     base: CopilotResponse, report: VerificationReport, model: str) -> CopilotResponse:
        cited_ids = {i for o in d.key_observations for i in o.finding_ids}
        for t in [d.direct_answer, d.interpretation, *[o.text for o in d.key_observations]]:
            cited_ids |= set(re.findall(r"\{(F\d+)\}", t))
        cited = [f for f in findings if f.fid in cited_ids] or findings[:10]
        return CopilotResponse(
            question=q, kind="answer", source="live_ai_verified", spec=spec,
            direct_answer=render(d.direct_answer, findings),
            observations=[render(o.text, findings) for o in d.key_observations],
            interpretation=render(d.interpretation, findings),
            uncertainty=[render(u, findings) for u in d.uncertainty],
            missing_information=base.missing_information,
            suggested_follow_up=render(d.suggested_follow_up, findings),
            next_questions=[render(x, findings) for x in d.next_questions][:3] or base.next_questions,
            evidence=cited, table=base.table, table_title=base.table_title, scope_note=base.scope_note,
            verification=report, tools=base.tools, model=model, includes_recorded_ai=base.includes_recorded_ai, live_attempted=True,
        )


# ---- deterministic assembly -------------------------------------------------------------------------------------


def dedupe(items: Any) -> list[str]:
    return list(dict.fromkeys(str(x) for x in items if x))


def number_findings(results: list[ToolResult]) -> list[Finding]:
    out: list[Finding] = []
    for r in results:
        for f in r.findings:
            f.fid = f"F{len(out) + 1}"
            out.append(f)
    return out


def simplify(text: str) -> str:
    t = re.sub(r"\s*\(([^)]*)\)", "", text)
    return re.sub(r"\s+", " ", t).strip()


NEXT_BY_INTENT = {
    Intent.planning_summary: ["Show me the top 10 exceptions", "Which region has the most listed exceptions?"],
    Intent.top_exceptions: ["Why was the top product flagged?", "Which products have the largest forecast deviations?"],
    Intent.exception_details: ["What evidence supports this explanation?", "Has the forecast already been revised?", "What information is missing?"],
    Intent.investigation_evidence: ["What are the competing explanations?", "Is there sufficient evidence to recommend a change?"],
    Intent.forecast_vs_actual: ["Show me the previous period", "Why was this product flagged?"],
    Intent.forecast_revision: ["Should I adjust this forecast?", "Increase the forecast by 10%"],
    Intent.recommendation_evidence: ["What would change your recommendation?", "What information is missing?"],
}


def deterministic_response(q: str, spec: QuerySpec, results: list[ToolResult], findings: list[Finding]) -> CopilotResponse:
    ok = [r for r in results if r.ok]
    direct = " ".join(r.summary for r in ok if r.summary)
    obs = [f"{f.label}: {f.display}" + (f" ({f.period})" if f.period else "") for f in findings if f.kind != "missing"][:8]
    tab = next((r for r in ok if r.table), None)
    return CopilotResponse(
        question=q, kind="answer", source="deterministic", spec=spec, direct_answer=direct or "No data answers this question.",
        observations=obs, missing_information=dedupe(m for r in results for m in r.missing)[:10],
        evidence=[f for f in findings if f.kind != "missing"][:25], table=tab.table if tab else [], table_title=tab.table_title if tab else "",
        scope_note=" ".join(dedupe(r.scope_note for r in ok if r.scope_note)), tools=[r.tool for r in results],
        next_questions=NEXT_BY_INTENT.get(spec.intent, HELP_QUESTIONS[:2]),
        includes_recorded_ai=any(f.kind == "recorded_ai" for f in findings),
    )
