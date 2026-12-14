def notification_payload(row) -> dict:
    return {
        "id": str(row.id),
        "kind": row.kind,
        "title": row.title,
        "body": row.body,
        "link": row.link,
        "workstation": None if row.workstation_id is None else str(row.workstation_id),
        "gap_start": row.gap_start,
        "gap_end": row.gap_end,
        "gap_date": row.gap_date,
        "unexplained_seconds": row.unexplained_seconds,
        "escalated": row.escalated,
        "created_at": row.created_at,
        "read_at": row.read_at,
        "resolved_at": row.resolved_at,
        "stale_at": row.stale_at,
    }
