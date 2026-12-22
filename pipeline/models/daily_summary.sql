-- Daily summary: exactly one row per loss_date and state (data rule 3).
-- Finance and actuarial read this table every morning.
-- Rebuilt in full from claims_latest on every run, so a retry cannot add rows, and a late update
-- replaces the old figures (even if it moves a claim to another loss date or state).
DELETE FROM daily_summary;
INSERT INTO daily_summary (loss_date, state, claim_count, total_incurred)
SELECT loss_date, state, count(*), round(sum(incurred_amount), 2)
FROM claims_latest
WHERE incurred_amount >= 0
GROUP BY loss_date, state;
