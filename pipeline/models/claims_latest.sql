-- One row per claim: the latest version of each claim (data rule 1).
-- updated_at is NOT unique per claim: the claims system can send two versions with the same
-- updated_at, and a retried load repeats rows. row_number() with event_id as the tie-breaker
-- keeps exactly one row per claim, whatever is in raw_claims.
DROP TABLE IF EXISTS claims_latest;
CREATE TABLE claims_latest AS
SELECT event_id, claim_id, policy_id, loss_date, state, incurred_amount, updated_at
FROM (
    SELECT r.*,
           row_number() OVER (PARTITION BY claim_id ORDER BY updated_at DESC, event_id DESC) AS rn
    FROM raw_claims r
)
WHERE rn = 1;
