"""The gap interview in the run report and on the dashboard."""
import unittest
from datetime import timedelta

from jobinthebag import dashboard, db, gaps, workflow
from jobinthebag.config import db_path
from tests.test_dashboard import NOW, DashboardCase


class GapsSurface(DashboardCase):
    def conn(self):
        conn = db.connect(db_path(self.home))
        self.addCleanup(conn.close)
        return conn

    def topics(self, *names):
        conn = self.conn()
        for i, name in enumerate(names):
            key = self.add("ready", company=f"Gap{i}")
            gaps.collect(conn, key, [{"topic": name, "text": f"{name} missing"}], NOW)
        return conn

    def report(self, conn, **counts):
        rid = db.start_run(conn, NOW - timedelta(days=1), NOW)
        for k, v in counts.items():
            db.set_count(conn, rid, k, v)
        db.finish_run(conn, rid, NOW)
        conn.commit()
        return workflow.build_report(conn, db.get_run(conn, rid), self.home)

    def test_report_says_interview_due(self):
        conn = self.topics("RxJS")
        self.assertIn("Gap interview due: 1 topic(s) from 1 job(s). Run /jobinthebag:gaps or use Fill gaps on the "
                      "dashboard.", self.report(conn))

    def test_report_silent_when_not_due(self):
        conn = self.topics("RxJS")
        gaps.set_last_interview(conn, NOW - timedelta(days=2))
        self.assertNotIn("Gap interview due", self.report(conn))

    def test_report_notes_gap_after_yes(self):
        conn = self.conn()
        text = self.report(conn, _gap_after_yes=["RxJS for Acme"])
        self.assertIn("The critic still sees a gap in RxJS for Acme", text)

    def test_dashboard_fill_gaps_row(self):
        conn = self.topics("RxJS", "Go")
        gaps.set_last_interview(conn, NOW - timedelta(days=2))
        html = dashboard.render(self.collect())
        self.assertIn("Fill gaps (2)", html)
        self.assertIn('data-cmd="/jobinthebag:gaps"', html)
        self.assertNotIn("Interview due", html)
        gaps.set_last_interview(conn, NOW - timedelta(days=8))
        self.assertIn("Interview due", dashboard.render(self.collect()))

    def test_dashboard_no_row_without_topics(self):
        self.add("ready", company="Alpha")
        html = dashboard.render(self.collect())
        self.assertNotIn("Fill gaps", html)


if __name__ == "__main__":
    unittest.main()
