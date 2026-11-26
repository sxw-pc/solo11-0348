from . import attempts, evidence, spool

HANDLERS = {
    "configure": spool.configure, "reserve": spool.reserve, "append": spool.append,
    "seal": spool.seal, "retire": spool.retire,
    "grant": evidence.grant, "revoke": evidence.revoke, "wire": evidence.wire, "effect": evidence.effect,
    "begin": attempts.begin, "pull": attempts.pull, "close": attempts.close,
}
