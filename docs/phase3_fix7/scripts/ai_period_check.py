"""fix7 diagnostic: wrong-period citations (amendment R4) and fluctuation+bias in the 177 recorded AI answers.
Replay only (each answer under its own ruleset); no API call. Usage: PYTHONPATH=. python docs/phase3_fix7/scripts/ai_period_check.py <out json>"""
import json, importlib.util, sys
from collections import Counter
from pathlib import Path
from mfa.investigation import history as h, runner as rn
from mfa.investigation.settings import default_settings
from mfa.investigation.tools import frn_open
from mfa.model_validation.eval_investigation import _case
spec=importlib.util.spec_from_file_location("cr", "docs/phase3_fix7/scripts/compare_rulesets.py"); cr=importlib.util.module_from_spec(spec); spec.loader.exec_module(cr)
rs=importlib.util.spec_from_file_location("rc", "docs/phase4_1_integration/scripts/replay_check.py"); rc=importlib.util.module_from_spec(rs); rs.loader.exec_module(rc)
s=default_settings(); con, cases = frn_open(s), rn.load_frn_cases(s)
out=[]; c=Counter()
for exp, p in rc.RECORDED.items():
    for line in Path(p).read_text().splitlines():
        row=json.loads(line)
        if row["verification"] is None: continue
        case=_case(cases,row["case_id"]); hist=h.replay_recorded(con,s,case,row)
        v=cr.violations(hist)
        out.append({"experiment":exp,"case_id":row["case_id"],"arm":row["arm"],"recorded":hist.report.state,"T1":v["T1"],"T2":v["T2"],"T4":v["T4"]})
for r in out: c[(r["recorded"], bool(r["T4"]), r["T1"])]+=1
print("answers", len(out)); print("(recorded state, wrong-period citation, fluct+bias):", dict(c))
print("accepted with wrong-period citation:", [(r["experiment"],r["case_id"],r["arm"],[(w["finding"],w["metric"],w["period_end"]) for w in r["T4"]]) for r in out if r["T4"] and r["recorded"]!="rejected"][:12])
json.dump(out, open(sys.argv[1],"w"), indent=1)
