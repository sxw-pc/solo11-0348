import random

from bodyspool import store
from bodyspool.service import HANDLERS
from .support import Scenario


class SegmentTest(Scenario):
    def test_random_chunk_and_pull_boundaries_preserve_exact_bytes_across_restart(self):
        self.issue("configure", "spool_configured", byte_capacity=512, body_limit=2)
        rng = random.Random(83)
        original = rng.randbytes(293)
        self.issue("reserve", "body_reserved", body="actual", length=len(original))
        offset = 0
        while offset < len(original):
            data = original[offset:offset + rng.randrange(1, 12)]
            result = self.issue("append", "chunk_appended", body="actual", offset=offset, data_hex=data.hex())
            offset += len(data)
            self.assertEqual(result["frontier"], offset)
        self.issue("seal", "body_sealed", body="actual", sha256=store.sha(original))
        self.issue("begin", "attempt_opened", body="actual", attempt="one", upstream="live")
        offset = 0
        collected = bytearray()
        while offset < len(original):
            limit = rng.randrange(1, 17)
            if offset:
                self.issue("pull", "replay_frontier_mismatch", attempt="one", offset=offset - 1, max_bytes=limit)
            result = self.issue("pull", "body_bytes", attempt="one", offset=offset, max_bytes=limit)
            self.assertEqual(result["data_hex"], original[offset:offset + limit].hex())
            collected.extend(bytes.fromhex(result["data_hex"]))
            offset = result["frontier"]
            if rng.randrange(4) == 0:
                self.restart()
        self.assertEqual(collected, original)
        self.issue("close", "attempt_delivered", attempt="one", disposition="delivered")
        self.verified()

    def test_idempotent_pull_recovers_actual_archived_slice_without_advancing_twice(self):
        self.issue("configure", "spool_configured", byte_capacity=10, body_limit=1)
        self.issue("reserve", "body_reserved", body="binary", length=3)
        self.issue("append", "chunk_appended", body="binary", offset=0, data_hex="0100ff")
        self.issue("seal", "body_sealed", body="binary", sha256=store.sha(bytes([1, 0, 255])))
        self.issue("begin", "attempt_opened", body="binary", attempt="cursor", upstream="live")
        arguments = dict(attempt="cursor", offset=0, max_bytes=2)
        first = store.update(self.db, HANDLERS, "lost-reply", "pull", arguments)
        self.index += 1
        self.restart()
        self.assertEqual(store.update(self.db, HANDLERS, "lost-reply", "pull", arguments), first)
        self.assertEqual(first["data_hex"], "0100")
        self.assertEqual(self.issue("pull", "body_bytes", attempt="cursor", offset=2, max_bytes=2)["data_hex"], "ff")
        self.verified()
