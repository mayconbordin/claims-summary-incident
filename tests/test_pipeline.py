import sqlite3
import tempfile
import unittest
from pathlib import Path

from pipeline.quality import check_quality
from pipeline.run import run_batch

DATA = Path(__file__).parent.parent / "data"
DAY3 = DATA / "claims_2025-01-03.csv"
DAY4 = DATA / "claims_2025-01-04.csv"


def summary(conn):
    return {(d, s): (c, t) for d, s, c, t in conn.execute(
        "SELECT loss_date, state, claim_count, total_incurred FROM daily_summary")}


def rows(conn):
    return sorted(conn.execute("SELECT * FROM daily_summary"))


def run(*files):
    conn = sqlite3.connect(":memory:")
    for f in files:
        run_batch(conn, f)
    return conn


class PipelineTests(unittest.TestCase):
    def test_first_batch_summary(self):
        conn = run(DAY3)
        self.assertEqual(summary(conn)[("2025-01-02", "CA")], (1, 8000.0))
        self.assertEqual(summary(conn)[("2025-01-02", "TX")], (2, 16500.5))

    def test_negative_amounts_are_excluded(self):
        conn = run(DAY3)
        self.assertNotIn(-50.0, [t for _, t in summary(conn).values()])

    def test_same_file_twice_changes_nothing(self):
        self.assertEqual(rows(run(DAY3, DAY3)), rows(run(DAY3)))
        self.assertEqual(rows(run(DAY3, DAY4, DAY4)), rows(run(DAY3, DAY4)))

    def test_late_update_replaces_published_day(self):
        # C100 goes from 12,500.50 to 15,000.00 on 2025-01-04.
        conn = run(DAY3, DAY4)
        self.assertEqual(
            conn.execute("SELECT claim_count, total_incurred FROM daily_summary"
                         " WHERE loss_date = '2025-01-02' AND state = 'TX'").fetchall(),
            [(2, 19000.0)])

    def test_same_updated_at_keeps_greater_event_id(self):
        # C105: events 6 and 7 share updated_at; event 7 (2,500.00) wins.
        conn = run(DAY4)
        self.assertEqual(summary(conn)[("2025-01-03", "NY")], (1, 2500.0))

    # Small purpose-built files for the cases the daily files do not cover.

    def test_rule1_greatest_updated_at_wins_over_greater_event_id(self):
        # A correction from the claims system arrives with a greater event_id but an older updated_at.
        conn = run(self.csv("21,K1,P1,2025-02-01,FL,700.00,2025-02-02T10:00:00"),
                   self.csv("22,K1,P1,2025-02-01,FL,300.00,2025-02-02T09:00:00"))
        self.assertEqual(rows(conn), [("2025-02-01", "FL", 1, 700.0)])

    def test_rule1_tie_on_updated_at_greater_event_id_wins_whatever_file_order(self):
        for lines in (["31,K2,P2,2025-02-01,GA,600.00,2025-02-02T09:00:00",
                       "30,K2,P2,2025-02-01,GA,500.00,2025-02-02T09:00:00"],
                      ["30,K2,P2,2025-02-01,GA,500.00,2025-02-02T09:00:00",
                       "31,K2,P2,2025-02-01,GA,600.00,2025-02-02T09:00:00"]):
            with self.subTest(order=[line[:2] for line in lines]):
                self.assertEqual(rows(run(self.csv(*lines))), [("2025-02-01", "GA", 1, 600.0)])

    def test_rule2_claim_whose_latest_version_is_negative_is_excluded(self):
        conn = run(self.csv("40,K3,P3,2025-02-01,FL,900.00,2025-02-02T09:00:00",
                            "41,K4,P4,2025-02-01,FL,100.00,2025-02-02T09:00:00"),
                   self.csv("42,K3,P3,2025-02-01,FL,-900.00,2025-02-03T09:00:00"))
        self.assertEqual(rows(conn), [("2025-02-01", "FL", 1, 100.0)])

    def test_rule3_late_update_moving_a_claim_leaves_no_stale_row(self):
        conn = run(self.csv("50,K5,P5,2025-02-01,FL,800.00,2025-02-02T09:00:00"),
                   self.csv("51,K5,P5,2025-01-31,GA,800.00,2025-02-03T09:00:00"))
        self.assertEqual(rows(conn), [("2025-01-31", "GA", 1, 800.0)])

    def csv(self, *lines):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "claims.csv"
        path.write_text("event_id,claim_id,policy_id,loss_date,state,incurred_amount,updated_at\n"
                        + "\n".join(lines) + "\n")
        return path

    def test_incident_replay_matches_claims_system(self):
        # The incident: 2025-01-03 run twice (retry), then 2025-01-04.
        conn = run(DAY3, DAY3, DAY4)
        self.assertEqual(summary(conn), {
            ("2025-01-02", "CA"): (1, 8000.0),
            ("2025-01-02", "TX"): (2, 19000.0),
            ("2025-01-03", "NY"): (1, 2500.0),
            ("2025-01-03", "TX"): (1, 1000.0),
        })

    def test_quality_checks_pass_on_correct_data(self):
        self.assertEqual(check_quality(run(DAY3, DAY3, DAY4)), [])

    def test_quality_checks_catch_broken_tables(self):
        for sql in [
            "INSERT INTO daily_summary SELECT * FROM daily_summary WHERE rowid = 1",
            "INSERT INTO claims_latest SELECT * FROM claims_latest WHERE rowid = 1",
            "UPDATE daily_summary SET total_incurred = total_incurred + 1 WHERE rowid = 1",
            "DELETE FROM daily_summary WHERE rowid = 1",
        ]:
            with self.subTest(sql=sql):
                conn = run(DAY3, DAY4)
                conn.execute(sql)
                self.assertNotEqual(check_quality(conn), [])


if __name__ == "__main__":
    unittest.main()
