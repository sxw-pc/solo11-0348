from contextlib import closing
from pathlib import Path
import tempfile
import unittest

from bodyspool import store
from bodyspool.__main__ import SCHEMA
from bodyspool.service import HANDLERS

MODULE = "bodyspool"
TABLES = ["bodies","wire_proofs","attempts"]


class Scenario(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.db_path = Path(folder) / "business.sqlite"
        self.db = self.enterContext(closing(store.connect(self.db_path)))
        store.initialize(self.db, SCHEMA)
        self.index = 0

    def issue(self, op, expected, **args):
        self.index += 1
        answer = store.update(self.db, HANDLERS, f"req-{self.index}", op, args)
        self.assertEqual(answer["status"], expected, answer)
        return answer

    def restart(self):
        self.db.close()
        self.db = self.enterContext(closing(store.connect(self.db_path)))

    def verified(self):
        with closing(store.connect(self.db_path, readonly=True)) as source:
            source.execute("BEGIN")
            replay = store.audit(source, SCHEMA, HANDLERS)
        self.assertTrue(replay["verified"], replay)
        self.assertEqual(replay["replayed_requests"], self.index)
