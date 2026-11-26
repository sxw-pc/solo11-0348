# Proxy Retry Body Spool

A local proxy simulator for the question “can another downstream attempt send the original request body?” It models upload of binary request bytes, admission pressure, and independent transport and effect facts. It runs with Python 3.11+ and SQLite from the standard library. There is no socket, real proxy, remote ledger, or user authentication. The fixture operators stand for already trusted observers.

| Subsystem | Operations | Business data |
| --- | --- | --- |
| Body storage | configure, reserve, append, seal, retire | Reservations, byte chunks, sealed content identity |
| Proof authority | grant, revoke, wire, effect | Route grants, observed emitted byte counts, independently resolved effects |
| Downstream attempts | begin, pull, close | Attempt chain, per-attempt byte frontier and emitted-to-adapter slice receipts |


```text
python -B -m bodyspool --db demo.sqlite demo
python -B -m bodyspool --db demo.sqlite snapshot attempts
python -B -m bodyspool --db demo.sqlite audit
python -B -m unittest discover -s tests -t . -v
```

The capacity applies to active declared body bytes and active body count, including receiving bodies. A cursor admits only contiguous chunks and accepts an exact retransmission as recovery. Seal requires the actual declared byte count and SHA-256. Retiring a body releases its quota and removes live chunks. An active attempt prevents retirement. A closed uncertain attempt preserves the body unless explicitly abandoned. Archive records remain for replay, so the working-spool capacity is independent of evidence retention.

A pull offers original bytes to the adapter and records the end of that slice. Offered bytes and wire-emitted bytes are separate facts. A failed socket command alone supplies no transport or effect evidence. A wire-only route accepts a final zero-emission observation. A separately issued rollback-backed route can also accept independently confirmed rollback of the first attempt's effect after some bytes were observed on its wire. A committed effect closes the retry opportunity and carries the existing business reference. Unknown evidence can be resolved to a terminal observation and final evidence is immutable. The current failed predecessor is the only candidate for retry, preventing competing attempts to replay the same body.

The demo reserves CART=7, confronts quota and gaps, emits a prefix, records an unknown effect, then receives independent rollback evidence. A wire-only route declines and a separately authorized recovery route opens an attempt that offers the full original byte sequence. Observed distances, bandwidth, deadlines and idempotency keys play no part in authorization.

Every command commits the original JSON input and outcome with the business changes. Repeating the same request identifier retrieves the original result. A stale frontier cannot skip or duplicate bytes. Snapshot, export and audit use a read-only SQLite transaction. Audit re-executes archived originals in a fresh in-memory database and compares all materialized and historical records. It exits with status 1 on divergence.
