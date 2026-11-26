"""Decide which attempt may open and offer the original sealed bytes."""
from . import evidence, spool
from .store import get, integer, label, require, sha


def begin(db, args):
    attempt, body = map(label, (args["attempt"], args["body"]))
    record = spool.body_record(db, body)
    require(record["state"] == "sealed", "body_not_sealed")
    require(not get(db, "SELECT 1 FROM attempts WHERE attempt=?", attempt), "attempt_exists")
    latest = get(db, "SELECT * FROM attempts WHERE body=? ORDER BY ordinal DESC LIMIT 1", body)
    prior, grant_id, basis = None, None, "initial"
    ordinal = 1
    if latest:
        require(latest["state"] == "failed", "predecessor_not_failed")
        prior, grant_id = label(args["predecessor"]), label(args["grant"])
        require(prior == latest["attempt"], "predecessor_superseded", latest=latest["attempt"])
        grant = get(db, "SELECT * FROM routes WHERE grant_id=?", grant_id)
        require(grant and grant["active"], "route_unauthorized")
        basis = evidence.basis(db, prior, grant)
        upstream, ordinal = grant["upstream"], latest["ordinal"] + 1
    else:
        require("predecessor" not in args and "grant" not in args, "initial_predecessor_invalid")
        upstream = label(args["upstream"])
    db.execute("INSERT INTO attempts VALUES (?,?,?,?,?,?,0,'open',NULL)",
               (attempt, body, grant_id, upstream, prior, ordinal))
    return {"status": "attempt_opened", "attempt": attempt, "upstream": upstream,
            "basis": basis, "length": record["declared"], "sha256": record["digest"]}


def pull(db, args):
    attempt = label(args["attempt"])
    record = evidence.attempt_record(db, attempt)
    require(record["state"] == "open", "attempt_closed")
    body = spool.body_record(db, record["body"])
    offset, limit = integer(args["offset"], 0, body["declared"]), integer(args["max_bytes"], 1, 65536)
    require(offset == record["offered"], "replay_frontier_mismatch", frontier=record["offered"])
    end = min(offset + limit, body["declared"])
    if end == offset:
        return {"status": "body_end", "frontier": end}
    data = spool.byte_slice(db, record["body"], offset, end)
    db.execute("INSERT INTO slices VALUES (?,?,?,?)", (attempt, offset, end, sha(data)))
    db.execute("UPDATE attempts SET offered=? WHERE attempt=?", (end, attempt))
    return {"status": "body_bytes", "data_hex": data.hex(), "frontier": end, "complete": end == body["declared"]}


def close(db, args):
    attempt = label(args["attempt"])
    record = evidence.attempt_record(db, attempt)
    disposition = args["disposition"]
    require(disposition in ("failed", "delivered"), "invalid_disposition")
    reason = label(args["reason"]) if disposition == "failed" else None
    if record["state"] != "open":
        require(record["state"] == disposition and record["failure"] == reason, "attempt_close_conflict")
        return {"status": "attempt_close_recovered", "offered": record["offered"]}
    if disposition == "delivered":
        body = spool.body_record(db, record["body"])
        require(record["offered"] == body["declared"], "attempt_body_incomplete", frontier=record["offered"])
    db.execute("UPDATE attempts SET state=?,failure=? WHERE attempt=?", (disposition, reason, attempt))
    return {"status": "attempt_" + disposition, "attempt": attempt, "offered": record["offered"]}
