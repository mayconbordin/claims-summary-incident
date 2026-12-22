# Notes

## What went wrong
Three bugs in the pipeline, plus tests that never ran into them. Replaying what the orchestrator did
(2025-01-03 run twice, then 2025-01-04) gives exactly finance's figure: TX 2025-01-02 adds up to
9 claims and $72,501.50. The correct figure is 2 claims and $19,000.00 (C100 at $15,000 + C104 at $4,000).

1. **`daily_summary` only appended.** Each run INSERTed rows for the loss dates in the file and never
   removed the old ones. So the retry and the late C100 update each added another set of rows for
   2025-01-02, and finance's sum counted them all (breaks rules 3 and 4).
2. **The retry loaded the raw file twice.** `raw_claims` had no protection against loading the same
   event again, so every 2025-01-03 row was in it twice.
3. **`claims_latest` kept ties.** It used `rank()` ordered only by `updated_at`, assuming
   `updated_at` is unique per claim. It is not: the duplicate rows from the retry tie (C101, C102,
   C104 appeared twice, so one run alone said TX = 4 claims), and C105 has two real versions with the
   same `updated_at`, so NY was counted 2 claims / $4,800 instead of 1 / $2,500 (breaks rule 1).
4. **The tests only covered one run of one file**, so a retry, a late update and a tie were never
   tested, and nothing checked that each key had only one row.

Negative amounts (rule 2) were handled correctly.

## What I changed
- `claims_latest.sql`: `row_number()` ordered by `updated_at DESC, event_id DESC`, so there is always
  exactly one version per claim, picked as rule 1 says, even if raw data has duplicates.
- `daily_summary.sql`: deletes everything and rebuilds from `claims_latest` on every run, so there is
  one row per loss date and state. A late update replaces the old figures, even when it moves a claim to
  another loss date or state. The data is small, so a full rebuild is cheap. If it grows, rebuild only
  the affected days, including the old date or state of any claim that moved.
- `run.py`: a unique index on `raw_claims.event_id` with `INSERT OR IGNORE`, so a retried load adds
  nothing. The whole run is one transaction (no `executescript`, which commits mid-run), so a run that
  fails or times out leaves the previous summary untouched.
- **Safe to run again:** the same file gives the same result every time (tested). Running everything
  again from scratch, or rebuilding from the existing raw data, gives the correct numbers.
- `quality.py`: checks for one row per claim in `claims_latest`, one row per loss date and state in
  `daily_summary`, and that `daily_summary` matches a fresh aggregation of `claims_latest` in both
  directions (missing, extra or changed rows). On the incident data these checks fail; on correct data
  they report nothing.
- Tests: retry, late update, tie on `updated_at`, the full incident replay, and the quality checks.
  4 of the new tests fail on the old code.

## Message to finance and the team
**To Priya:** You were right, the summary overstated claims. A retried load and a late update to C100
were added on top of the existing rows instead of replacing them. Also, when a claim had two versions
with the same timestamp, both were counted. The claims system's figures are correct. Corrected
summary: 2025-01-02 CA 1 claim / $8,000.00, TX 2 / $19,000.00; 2025-01-03 NY 1 / $2,500.00,
TX 1 / $1,000.00. Please don't use any `daily_summary` figures from before the fix. The fix is ready;
once it is deployed we will rebuild the table and send you a reconciliation against the claims
system before you use it again. From now on the summary has exactly one row per loss date and state,
so you won't need to add rows up.

**To the team:** the pipeline must be idempotent, because the orchestrator retries. Each run must
replace its outputs, never append to them. Don't rely on an assumption like "updated_at is unique"
without a test. The quality checks now run after every batch and must pass before the summary is
published. A failure stops publication and pages on-call. New tests must cover retries, late
updates and ties. We'll also check whether other pipelines use the same append-only pattern.
