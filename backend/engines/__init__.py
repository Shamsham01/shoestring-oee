"""Pure-Python calculation engines.

Nothing in this package may import Django, the ORM or HTTP code. Engines take
plain values and return plain values so they can be unit-tested without a
database. The quantity model, Target Learning arithmetic, and the OEE and ETA
functions live here. Learning does not resolve a standard. A rolling value
is not an approved standard. OEE does not store a period cache.
"""
