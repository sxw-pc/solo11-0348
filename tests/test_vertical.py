from bodyspool.store import sha
from .support import Scenario


class RetryScenarios(Scenario):
    def configure(self, byte_capacity=14, body_limit=4):
        self.issue("configure", "spool_configured", byte_capacity=byte_capacity, body_limit=body_limit)

    def reserve(self, body, count, expected="body_reserved"):
        return self.issue("reserve", expected, body=body, length=count)

    def append(self, body, offset, data, expected="chunk_appended"):
        return self.issue("append", expected, body=body, offset=offset, data_hex=data.hex())

    def seal(self, body, content, expected="body_sealed"):
        return self.issue("seal", expected, body=body, sha256=sha(content))

    def prepare(self, data=b"abc123", body="order"):
        self.reserve(body, len(data))
        if data:
            self.append(body, 0, data)
        self.seal(body, data)

    def begin(self, attempt, expected="attempt_opened", body="order", **args):
        return self.issue("begin", expected, attempt=attempt, body=body, **args)

    def pull(self, attempt, offset, max_bytes, expected="body_bytes"):
        return self.issue("pull", expected, attempt=attempt, offset=offset, max_bytes=max_bytes)

    def close(self, attempt, disposition="failed", expected=None, reason="line-reset"):
        args = {"reason": reason} if disposition == "failed" else {}
        return self.issue("close", expected or "attempt_" + disposition, attempt=attempt,
                          disposition=disposition, **args)

    def grant(self, name, policy, upstream="backup", expected="route_granted", issuer=None):
        if issuer is None:
            issuer = "transport-control" if policy == "wire-only" else "effect-control"
        self.issue("grant", expected, grant=name, policy=policy, issuer=issuer, upstream=upstream)

    def wire(self, attempt, emitted, expected=None, observer="wire:original"):
        status = expected or ("wire_emitted" if emitted else "wire_unsent")
        return self.issue("wire", status, attempt=attempt, emitted=emitted, observer=observer)

    def effect(self, attempt, disposition, data=b"abc123", expected=None, observer="ledger:original", ref="order-17"):
        return self.issue("effect", expected or "effect_" + disposition, attempt=attempt,
                          observer=observer, sha256=sha(data), disposition=disposition, business_ref=ref)

    def test_capacity_frontier_restart_and_unsent_proof_replays_original_bytes(self):
        self.configure(byte_capacity=8)
        self.reserve("order", 6)
        self.reserve("queued", 3, "spool_capacity")
        self.append("order", 3, b"XYZ", "chunk_gap")
        self.append("order", 0, b"a\0b")
        self.append("order", 0, b"aXb", "chunk_conflict")
        self.append("order", 0, b"a\0b", "chunk_recovered")
        self.restart()
        self.seal("order", b"a\0bXYZ", "body_incomplete")
        self.append("order", 3, b"XYZ")
        self.seal("order", b"XXXXXX", "body_digest_mismatch")
        self.seal("order", b"a\0bXYZ")
        self.begin("first", upstream="original")
        self.pull("first", 0, 4)
        self.close("first")
        self.grant("transport", "wire-only")
        self.begin("retry", "wire_proof_missing", predecessor="first", grant="transport")
        self.wire("first", 0)
        self.assertEqual(self.begin("retry", predecessor="first", grant="transport")["basis"], "unsent")
        first = self.pull("retry", 0, 5)
        tail = self.pull("retry", first["frontier"], 20)
        self.assertEqual(bytes.fromhex(first["data_hex"] + tail["data_hex"]), b"a\0bXYZ")
        self.close("retry", "delivered")
        self.issue("retire", "body_retired", body="order")
        self.reserve("queued", 3)
        self.verified()

    def test_two_grants_same_failed_body_emission_and_rollback_change_eligibility(self):
        self.configure()
        self.prepare()
        self.begin("first", upstream="original")
        self.pull("first", 0, 4)
        self.close("first")
        self.wire("first", 4)
        self.effect("first", "unknown")
        self.grant("only", "wire-only", upstream="direct")
        self.grant("roll", "rollback-backed", issuer="transport-control", expected="route_issuer_mismatch")
        self.grant("roll", "rollback-backed", upstream="recovery")
        self.begin("retry", "effect_unconfirmed", predecessor="first", grant="roll")
        self.effect("first", "rolled_back", observer="wire:original", expected="effect_observer_mismatch")
        self.effect("first", "rolled_back", data=b"wrong", expected="effect_digest_mismatch")
        self.restart()
        self.effect("first", "rolled_back")
        self.begin("retry", "emission_forbids_wire_retry", predecessor="first", grant="only")
        opened = self.begin("retry", predecessor="first", grant="roll")
        self.assertEqual((opened["basis"], opened["upstream"]), ("rolled_back", "recovery"))
        self.assertEqual(self.pull("retry", 0, 20)["data_hex"], b"abc123".hex())
        self.close("retry", "delivered")
        self.verified()

    def test_committed_effect_prevents_duplicate_then_retires_live_chunks(self):
        self.configure(byte_capacity=8)
        self.prepare()
        self.begin("first", upstream="original")
        self.close("first", "delivered", "attempt_body_incomplete")
        self.pull("first", 0, 6)
        self.close("first")
        self.wire("first", 6)
        self.grant("roll", "rollback-backed")
        self.issue("retire", "retry_body_retained", body="order")
        self.effect("first", "committed", ref="order-17")
        blocked = self.begin("retry", "effect_already_committed", predecessor="first", grant="roll")
        self.assertEqual(blocked["business_ref"], "order-17")
        self.effect("first", "rolled_back", expected="effect_finalized")
        self.restart()
        self.assertEqual(self.issue("retire", "body_retired", body="order")["released_bytes"], 6)
        self.reserve("new-order", 8)
        self.assertFalse(list(self.db.execute("SELECT * FROM chunks")))
        self.verified()

    def test_stale_predecessor_and_inactive_grant_cannot_compete_for_body(self):
        self.configure()
        self.prepare()
        self.begin("first", upstream="original")
        self.close("first")
        self.wire("first", 0)
        self.grant("revoked", "wire-only")
        self.issue("revoke", "route_issuer_mismatch", grant="revoked", issuer="effect-control")
        self.issue("revoke", "route_revoked", grant="revoked", issuer="transport-control")
        self.begin("loser", "route_unauthorized", predecessor="first", grant="revoked")
        self.grant("live", "wire-only")
        self.begin("second", predecessor="first", grant="live")
        self.begin("loser", "predecessor_not_failed", predecessor="first", grant="live")
        self.close("second")
        self.wire("second", 0, observer="wire:backup")
        self.begin("loser", "predecessor_superseded", predecessor="first", grant="live")
        self.begin("third", predecessor="second", grant="live")
        self.verified()

    def test_zero_bodies_use_slots_and_are_sealed_and_delivered_without_slices(self):
        self.configure(byte_capacity=2, body_limit=1)
        self.prepare(b"")
        self.reserve("more", 0, "body_slots_exhausted")
        self.begin("first", upstream="original")
        self.pull("first", 0, 1, "body_end")
        self.close("first", "delivered")
        self.issue("retire", "body_retired", body="order")
        self.reserve("more", 0)
        self.verified()

    def test_wire_evidence_must_match_observer_and_offered_bound_and_is_immutable(self):
        self.configure()
        self.prepare()
        self.begin("first", upstream="original")
        self.wire("first", 0, "attempt_not_failed")
        self.pull("first", 0, 1)
        self.close("first")
        self.wire("first", 0, "wire_observer_mismatch", observer="ledger:original")
        self.wire("first", 2, "invalid_integer")
        self.wire("first", 1)
        self.wire("first", 1, "wire_proof_recovered")
        self.wire("first", 0, "wire_proof_conflict")
        self.verified()

    def test_abandon_releases_uncertain_body_without_creating_retry_eligibility(self):
        self.configure(byte_capacity=6)
        self.prepare()
        self.begin("first", upstream="original")
        self.issue("retire", "attempt_active", body="order", abandon=True)
        self.close("first")
        self.issue("retire", "retry_body_retained", body="order")
        self.issue("retire", "body_retired", body="order", abandon=True)
        self.grant("test", "wire-only")
        self.wire("first", 0)
        self.begin("retry", "body_not_sealed", predecessor="first", grant="test")
        self.reserve("queued", 6)
        self.verified()
