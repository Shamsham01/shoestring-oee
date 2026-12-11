"""Pure-Python calculation engines.

Nothing in this package may import Django, the ORM or HTTP code. Engines take
plain values and return plain values so they can be unit-tested without a
database. The quantity model and Target Learning arithmetic live here. OEE and
ETA are not implemented. Learning does not resolve a standard.
"""
