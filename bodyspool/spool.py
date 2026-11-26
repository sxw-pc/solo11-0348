"""Reserve body storage, preserve original chunks, and seal an exact byte stream."""
from .store import binary, get, integer, label, require, rows, sha


def configured(db):
    limit = get(db, "SELECT * FROM spool_limit WHERE id=1")
    require(limit is not None, "spool_unconfigured")
    return limit


def body_record(db, body):
    record = get(db, "SELECT * FROM bodies WHERE body=?", body)
    require(record is not None, "body_unknown")
    return record


def configure(db, args):
    capacity = integer(args["byte_capacity"], 1, 4 * 1024 * 1024)
    body_limit = integer(args["body_limit"], 0, capacity)
    require(not get(db, "SELECT 1 FROM spool_limit"), "already_configured")
    db.execute("INSERT INTO spool_limit VALUES (1,?,?)", (capacity, body_limit))
    return {"status": "spool_configured", "byte_capacity": capacity, "body_limit": body_limit}


def reserve(db, args):
    limit = configured(db)
    body = label(args["body"])
    declared = integer(args["length"], 0, limit["byte_capacity"])
    count, used = get(db, "SELECT count(*),COALESCE(sum(declared),0) FROM bodies WHERE state<>'retired'")
    require(not get(db, "SELECT 1 FROM bodies WHERE body=?", body), "body_exists")
    require(count < limit["body_limit"], "body_slots_exhausted")
    require(used + declared <= limit["byte_capacity"], "spool_capacity", available=limit["byte_capacity"] - used)
    db.execute("INSERT INTO bodies VALUES (?,?,0,NULL,'receiving')", (body, declared))
    return {"status": "body_reserved", "body": body, "reserved_bytes": used + declared}


def append(db, args):
    body = label(args["body"])
    record = body_record(db, body)
    require(record["state"] == "receiving", "body_not_receiving")
    offset = integer(args["offset"], 0, record["declared"])
    data = binary(args["data_hex"], min(record["declared"], 65536))
    require(bool(data), "empty_chunk")
    if offset < record["received"]:
        prior = get(db, "SELECT data FROM chunks WHERE body=? AND start=?", body, offset)
        require(prior and prior["data"] == data, "chunk_conflict", frontier=record["received"])
        return {"status": "chunk_recovered", "frontier": record["received"]}
    require(offset == record["received"], "chunk_gap", frontier=record["received"])
    end = offset + len(data)
    require(end <= record["declared"], "body_length_exceeded")
    db.execute("INSERT INTO chunks VALUES (?,?,?)", (body, offset, data))
    db.execute("UPDATE bodies SET received=? WHERE body=?", (end, body))
    return {"status": "chunk_appended", "frontier": end}


def byte_slice(db, body, start, end):
    frontier, buffer = start, bytearray()
    for chunk in rows(db, "SELECT start,data FROM chunks WHERE body=? AND start<? "
                      "AND start+length(data)>? ORDER BY start", body, end, start):
        base, content = tuple(chunk)
        lo, hi = max(start, base), min(end, base + len(content))
        require(lo == frontier, "body_integrity_gap", frontier=frontier)
        buffer.extend(content[lo - base:hi - base])
        frontier = hi
    require(frontier == end, "body_integrity_gap", frontier=frontier)
    return bytes(buffer)


def seal(db, args):
    body = label(args["body"])
    record = body_record(db, body)
    require(record["state"] != "retired", "body_retired")
    require(record["received"] == record["declared"], "body_incomplete", frontier=record["received"])
    digest = sha(byte_slice(db, body, 0, record["declared"]))
    require(args["sha256"] == digest, "body_digest_mismatch")
    if record["state"] == "sealed":
        return {"status": "body_seal_recovered", "sha256": digest}
    db.execute("UPDATE bodies SET state='sealed',digest=? WHERE body=?", (digest, body))
    return {"status": "body_sealed", "body": body, "sha256": digest}


def retire(db, args):
    body = label(args["body"])
    record = body_record(db, body)
    require(record["state"] != "retired", "body_retired")
    latest = get(db, "SELECT * FROM attempts WHERE body=? ORDER BY ordinal DESC LIMIT 1", body)
    if latest:
        require(latest["state"] != "open", "attempt_active")
        proof = get(db, "SELECT disposition FROM effect_proofs WHERE attempt=?", latest["attempt"])
        terminal = latest["state"] == "delivered" or (proof and proof["disposition"] == "committed")
        require(terminal or args.get("abandon") is True, "retry_body_retained")
    db.execute("DELETE FROM chunks WHERE body=?", (body,))
    db.execute("UPDATE bodies SET state='retired' WHERE body=?", (body,))
    return {"status": "body_retired", "released_bytes": record["declared"]}
