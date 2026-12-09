"""Pure-Python calculation engines.

Nothing in this package may import Django, the ORM or HTTP code. Engines take
plain values and return plain values so they can be unit-tested without a
database. Phase 2 contains the quantity model; learning, OEE and ETA engines
arrive in Phases 6 and 7.
"""
