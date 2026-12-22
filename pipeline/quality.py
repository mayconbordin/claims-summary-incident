"""Data quality checks the pipeline runs after every batch (task 3).

check_quality(conn) returns a list of problems found in claims_latest and daily_summary;
an empty list means the data is fine to publish.
"""
import sqlite3

TOLERANCE = 0.005  # totals are rounded to cents


def check_quality(conn: sqlite3.Connection) -> list[str]:
    problems: list[str] = []

    # claims_latest: one row per claim (data rule 1).
    for claim_id, n in conn.execute(
        "SELECT claim_id, count(*) FROM claims_latest GROUP BY claim_id HAVING count(*) > 1"
    ):
        problems.append(f"claims_latest has {n} rows for claim {claim_id}")

    # daily_summary: exactly one row per loss_date and state (data rule 3).
    for loss_date, state, n in conn.execute(
        "SELECT loss_date, state, count(*) FROM daily_summary GROUP BY loss_date, state HAVING count(*) > 1"
    ):
        problems.append(f"daily_summary has {n} rows for {loss_date} {state}")

    # daily_summary reconciles with claims_latest (data rules 2 and 3), in both directions,
    # so a missing, extra or changed row is reported.
    expected = {
        (d, s): (c, t) for d, s, c, t in conn.execute(
            "SELECT loss_date, state, count(*), sum(incurred_amount) FROM claims_latest"
            " WHERE incurred_amount >= 0 GROUP BY loss_date, state")
    }
    actual: dict = {}
    for d, s, c, t in conn.execute(
        "SELECT loss_date, state, sum(claim_count), sum(total_incurred) FROM daily_summary GROUP BY loss_date, state"
    ):
        actual[(d, s)] = (c, t)
    for key in sorted(expected.keys() | actual.keys(), key=str):
        if key not in actual:
            problems.append(f"daily_summary is missing {key[0]} {key[1]}")
        elif key not in expected:
            problems.append(f"daily_summary has {key[0]} {key[1]}, which has no claims in claims_latest")
        else:
            (ec, et), (ac, at) = expected[key], actual[key]
            if ec != ac or abs((et or 0) - (at or 0)) > TOLERANCE:
                problems.append(
                    f"daily_summary {key[0]} {key[1]} says {ac} claims / {at:.2f}; "
                    f"claims_latest gives {ec} claims / {et:.2f}")

    return problems
