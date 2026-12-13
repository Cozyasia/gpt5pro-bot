"""Explicit, immutable support account pilot; never grants bot administration."""
SUPPORT_TEST_IDS=frozenset({7753015434})

def support_test(uid):
    return type(uid) is int and uid in SUPPORT_TEST_IDS

def pilot_allowed(uid,owner_id):
    return type(uid) is int and uid>0 and (uid==owner_id or support_test(uid))
