"""Future item-code rules. Nothing here assigns a family.

Commercial product families are not Target Learning groups. A family is a
catalogue label. A Target Learning group, when that milestone exists, is a
separate set of products that share a cycle-time standard.

Administrator-approved item-code rules belong in a future table (site, pattern,
family, who approved it, and when). This function is the only place that table
may be read. It returns no family. The catalogue import does not call it, does
not infer a family from a description, and does not infer one from an item-code
prefix. A future suggestion has to appear in the import preview and wait for
the administrator to confirm it.
"""


def suggested_family(*, site_id, item_number):
    """Return no family. Item codes are not classified."""
    del site_id, item_number
    return None
