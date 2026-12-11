"""The reporting contract for this release.

OEE arithmetic lives only in ``engines.oee`` (definition ``OEE_V1``). It is not
expressed in SQL. A ``reporting`` schema of views would either copy that
arithmetic or be unable to return the same figures as Home. The supported
extract is the versioned HTTP API under ``/api/v1/export/``.

Power BI reads that extract. The PostgreSQL reporting role stays read-only and
is not the extract. The application works with that role unused, and the
database port stays unpublished.

The export views, the ``export`` management command, the dashboard download,
and ``docs/16-power-bi.md`` all use this choice.
"""

CONTRACT = "versioned_api"
