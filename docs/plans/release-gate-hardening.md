# Release gate hardening

## Scope
1. Workbench: only registered targets, audit every request, no redirect following.
2. Passport and deployment approval endpoints: ownership checks.
3. One strict rule for check results (`app/policy.py`); `standard` profile allows no high findings.
4. Source and artifact digests recorded at intake, build and test time; evidence re-hashed at gate time.
5. Release approvals (never by a participant) and time-limited risk exceptions.
6. `python -m app.cli gate` for CI, with narrow API tokens.
7. Pentest audit mode needs an approved, time-boxed engagement with a kill switch.
8. Load tests no longer run alongside other checks.
9. Restore the deleted tests.

## Rules
- An exception never changes a check's result; the gate considers it separately.
- A pass binds to one source digest and one artifact digest. Any change invalidates it.
- An approval binds to the exact runs, digests, policy version and exceptions it saw.
- API tokens can only read the release gate.

## Not covered
Frontend screens for approvals, exceptions, engagements and tokens. Real deployment.
The autonomous (LangGraph) path still records no digests, so it cannot issue a pass.
