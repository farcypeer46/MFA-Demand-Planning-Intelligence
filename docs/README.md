# Monthly Forecast Assistant (MFA) Documentation Index

## Start here

| Document | Read it for |
|---|---|
| [Architecture](ARCHITECTURE.md) | Which module does what, the planning-cycle run order and the data stores |
| [Model card](MODEL_CARD.md) | Forecast champion and investigation components: method, performance, limits |
| [Demonstration guide](DEMO_GUIDE.md) | How to show the workspace and what may be claimed |
| [Data distribution](DATA_DISTRIBUTION.md) | What data is and is not in the repository, and how to obtain it |
| [Hosted demonstration](DEPLOYMENT.md) | Streamlit Community Cloud settings, steps, and what a hosted app cannot do |
| [Solution handbook](MFA_Solution_Handbook.md) | Requirements, metric definitions, data dictionary, assumptions register, business rules, decision records, runbook, user guide, gate reviews |

## Evaluation plans

| Document | Status |
|---|---|
| [Pre-registered evaluation plan (v1)](MFA_Evaluation_Plan_PreRegistered.md) | Frozen 2026-12-20; its results are historical |
| [Revised evaluation plan (v2)](MFA_Evaluation_Plan_v2_Revised.md) | Applies to every result after 2026-12-20; dated amendments inside |
| [Plan history](evaluation_plan_history/) | Exact earlier versions with SHA-256 checksums |

## Review record

The project was built in phases, each closed by a review gate. The evidence packages are kept unchanged as the record
of what was measured and decided at each point. Later documents supersede earlier ones where they say so.

| Phase | Documents |
|---|---|
| 0 Requirements and design | [Phase 0 evidence](MFA_Phase0_Evidence_Package.md) |
| 1 Data | [Phase 1 evidence](MFA_Phase1_Evidence_Package.md), [remediation](MFA_Phase1_Remediation_Evidence_Package.md), [closure](MFA_Phase1_Closure_Report.md) |
| 2 Analytics and models | [Entry checks](MFA_Phase2_Entry_Check_Report.md), [Phase 2 evidence](MFA_Phase2_Evidence_Package.md), [remediation (current forecast results)](MFA_Phase2_Remediation_Evidence_Package.md) |
| 3 AI layer | [Phase 3 evidence](MFA_Phase3_Evidence_Package.md), [remediation](MFA_Phase3_Remediation_Evidence_Package.md), [live evaluation](MFA_Phase3_Live_Evaluation_Report.md), [technical fix](MFA_Phase3_Technical_Fix_and_Reevaluation.md), [fix 2](MFA_Phase3_Fix2_Remediation_Report.md), [fix 2 pilot](MFA_Phase3_Fix2_Live_Pilot_Report.md), [fix 3](MFA_Phase3_Fix3_Report.md), [final handover](MFA_Phase3_Final_Handover.md) |
| 4 Usability and operations | [Remediation](MFA_Phase4_Remediation_Evidence_Package.md), [business acceptance](MFA_Phase4_Final_Business_Acceptance.md), [integration record](phase4_1_integration/MFA_Phase4_1_Integration_Record.md), [UI data contract](MFA_UI_Data_Contract.md) |
| Independent audits | [Phase 4 preliminary audit](MFA_Phase4_Preliminary_Audit.md) |

Folders named `docs/phase*/` hold the scripts and recorded outputs cited by these documents.
