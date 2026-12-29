"""Board rows and the one-statement take."""

import threading
import unittest

from harness.board import db
from harness.board import tasks as board
from tests.support import CompanyTest


class TestBoard(CompanyTest):
    def add(self, **kw):
        conn = db.connect(self.company)
        try:
            return board.add(conn, self.company, title=kw.pop("title", "write a guide"),
                             agent=kw.pop("agent", "content-writer"), source="command", created_by="owner:maya", **kw)
        finally:
            conn.close()

    def test_add_and_get(self):
        task = self.add()
        self.assertEqual(task["state"], "open")
        self.assertTrue(task["id"].startswith("t-"))

    def test_add_refuses_empty_title(self):
        with self.assertRaises(board.TaskError):
            self.add(title=" ")

    def test_two_takers_never_get_the_same_task(self):
        task = self.add()
        wins = []

        def taker():
            conn = db.connect(self.company)
            try:
                wins.append(board.take(conn, task["id"], from_state="open", to_state="taken"))
            finally:
                conn.close()

        threads = [threading.Thread(target=taker) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(wins.count(True), 1)

    def test_two_ticks_never_start_two_checker_runs_for_one_task(self):
        from harness.runner import tick

        task = self.add()
        conn = db.connect(self.company)
        try:
            conn.execute("UPDATE tasks SET state = 'review' WHERE id = ?", (task["id"],))
        finally:
            conn.close()
        claims = []
        threads = [threading.Thread(target=lambda: claims.extend(tick.claim(self.company))) for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(claims, [(task["id"], True)])

    def test_one_open_task_per_job(self):
        self.add(job_name="stock-sync", agent="ops")
        with self.assertRaises(board.DuplicateJobTask):
            self.add(job_name="stock-sync", agent="ops")

    def test_update_refuses_state(self):
        task = self.add()
        conn = db.connect(self.company)
        try:
            with self.assertRaises(board.TaskError):
                board.update(conn, task["id"], state="done")
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
