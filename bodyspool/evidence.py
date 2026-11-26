"""Trusted fixture observers report transport and effect facts separately."""
from .store import get, integer, label, require

ISSUERS = {"transport-control": "wire-only", "effect-control": "rollback-backed"}


def attempt_record(db, attempt):
    record = get(db, "SELECT * FROM attempts WHERE attempt=?", attempt)
    require(record is not None, "attempt_unknown")
    return record


def grant(db, args):
    name, issuer, policy, upstream = map(label, (args["grant"], args["issuer"], args["policy"], args["upstream"]))
    require(ISSUERS.get(issuer) == policy, "route_issuer_mismatch")
    require(not get(db, "SELECT 1 FROM routes WHERE grant_id=?", name), "route_exists")
    db.execute("INSERT INTO routes VALUES (?,?,?,?,1)", (name, issuer, policy, upstream))
    return {"status": "route_granted", "grant": name, "policy": policy}


def revoke(db, args):
    grant_id, issuer = map(label, (args["grant"], args["issuer"]))
    grant = get(db, "SELECT issuer FROM routes WHERE grant_id=?", grant_id)
    require(grant and grant["issuer"] == issuer, "route_issuer_mismatch")
    db.execute("UPDATE routes SET active=0 WHERE grant_id=?", (grant_id,))
    return {"status": "route_revoked", "grant": grant_id}


def wire(db, args):
    attempt, observer = label(args["attempt"]), label(args["observer"])
    record = attempt_record(db, attempt)
    require(observer == "wire:" + record["upstream"], "wire_observer_mismatch")
    require(record["state"] == "failed", "attempt_not_failed")
    observed = integer(args["emitted"], 0, record["offered"])
    saved = get(db, "SELECT emitted FROM wire_proofs WHERE attempt=?", attempt)
    if saved:
        require(saved["emitted"] == observed, "wire_proof_conflict")
        return {"status": "wire_proof_recovered", "emitted": observed}
    db.execute("INSERT INTO wire_proofs VALUES (?,?,?)", (attempt, observer, observed))
    return {"status": "wire_unsent" if observed == 0 else "wire_emitted", "emitted": observed}


def effect(db, args):
    attempt, observer = label(args["attempt"]), label(args["observer"])
    record = attempt_record(db, attempt)
    require(observer == "ledger:" + record["upstream"], "effect_observer_mismatch")
    require(record["state"] == "failed", "attempt_not_failed")
    transport = get(db, "SELECT emitted FROM wire_proofs WHERE attempt=?", attempt)
    require(transport and transport["emitted"] > 0, "effect_without_emission")
    digest = get(db, "SELECT digest FROM bodies WHERE body=?", record["body"])["digest"]
    require(args["sha256"] == digest, "effect_digest_mismatch")
    disposition, business_ref = args["disposition"], label(args["business_ref"])
    require(disposition in ("unknown", "rolled_back", "committed"), "invalid_effect")
    saved = get(db, "SELECT disposition,business_ref FROM effect_proofs WHERE attempt=?", attempt)
    if saved:
        require(saved["business_ref"] == business_ref, "effect_reference_conflict")
        if saved["disposition"] == disposition:
            return {"status": "effect_proof_recovered", "disposition": disposition}
        require(saved["disposition"] == "unknown", "effect_finalized")
    db.execute("INSERT INTO effect_proofs VALUES (?,?,?,?,?) ON CONFLICT(attempt) DO UPDATE "
               "SET disposition=excluded.disposition", (attempt, observer, disposition, digest, business_ref))
    return {"status": "effect_" + disposition, "business_ref": business_ref}


def basis(db, prior, grant):
    transport = get(db, "SELECT emitted FROM wire_proofs WHERE attempt=?", prior)
    require(transport is not None, "wire_proof_missing")
    if transport["emitted"] == 0:
        return "unsent"
    outcome = get(db, "SELECT disposition,business_ref FROM effect_proofs WHERE attempt=?", prior)
    if outcome and outcome["disposition"] == "committed":
        require(False, "effect_already_committed", business_ref=outcome["business_ref"])
    require(grant["policy"] == "rollback-backed", "emission_forbids_wire_retry")
    require(outcome and outcome["disposition"] == "rolled_back", "effect_unconfirmed")
    return "rolled_back"
