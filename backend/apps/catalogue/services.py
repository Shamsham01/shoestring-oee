"""Preview and commit a product catalogue. Preview writes nothing.

Commit is one transaction for the whole file. A failure rolls the catalogue
and the audit row back. Products missing from the file are left as they are.
The item number and the product's UUID do not change. Events and jobs are not
updated. Changing a product's family does not rewrite a historical calculation:
events keep the product id they stored, and a future cycle-time standard has to
use the family that was in force at the time of production, not the family the
product has after this import. This import does not write that version.
"""

from __future__ import annotations

from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.catalogue.csvimport import (
    ERROR_SAMPLE_LIMIT,
    SAMPLE_LIMIT,
    parse_catalogue,
    read_upload,
    short_name,
)
from apps.catalogue.models import CatalogueImport
from apps.core.errors import ApiError
from apps.jobs.services import _check_key
from apps.masterdata.models import Product, ProductFamily, Site
from apps.masterdata.unit_of_measure import DEFAULT_UNIT_OF_MEASURE

_CHUNK = 2000


def _money_json(value):
    return str(value) if value is not None else None


def _row_sample_fields(row, columns):
    fields = {}
    if "unit_cost" in columns:
        fields["unit_cost"] = _money_json(row.unit_cost)
    if "selling_price" in columns:
        fields["selling_price"] = _money_json(row.selling_price)
    if "unit_of_measure" in columns and row.unit_of_measure is not None:
        fields["unit_of_measure"] = row.unit_of_measure
    return fields


def installation_site():
    """The one site this installation records. A second site is refused."""
    ids = list(Site.objects.order_by("pk").values_list("pk", flat=True)[:2])
    if len(ids) > 1:
        raise ApiError(
            "This installation has more than one site. The catalogue import stays off "
            "until only one site remains.",
            code="multiple_sites", status_code=409)
    if not ids:
        raise ApiError("There is no site to import into.", code="not_found", status_code=404)
    return Site.objects.get(pk=ids[0])


def _lock_site(site_id):
    # One bigint. The two-argument form takes 32-bit keys, which a UUID does not fit.
    key = int.from_bytes(site_id.bytes[:8], "big", signed=True)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [key])


def _chunks(values):
    values = list(values)
    for start in range(0, len(values), _CHUNK):
        yield values[start:start + _CHUNK]


def _load_products(site, codes):
    found = {}
    for chunk in _chunks(codes):
        rows = Product.objects.filter(site=site, code__in=chunk).values_list(
            "id", "code", "name", "description", "family_id", "is_active",
            "unit_cost", "selling_price", "unit_of_measure")
        for (pk, code, name, description, family_id, active, unit_cost, selling_price,
             unit_of_measure) in rows:
            found[code] = (
                pk, name, description, family_id, active, unit_cost, selling_price, unit_of_measure)
    return found


def _load_families(site, codes):
    found = {}
    for chunk in _chunks(codes):
        rows = ProductFamily.objects.filter(site=site, code__in=chunk).values_list(
            "id", "code", "name")
        for pk, code, name in rows:
            found[code] = (pk, name)
    return found


def _sample(rows, item, *, limit=SAMPLE_LIMIT):
    if len(rows) < limit:
        rows.append(item)


def _error_sample(rows, item):
    _sample(rows, item, limit=ERROR_SAMPLE_LIMIT)


class _Plan:
    def __init__(self, parsed):
        self.parsed = parsed
        self.created = []
        self.updated = []
        self.unchanged = 0
        self.new_families = []
        self.samples = {
            "new": [], "updates": [], "unchanged": [],
            "new_families": [], "errors": [], "warnings": [],
        }
        self.warning_count = 0
        self.error_count = parsed.error_count

    def as_counts(self):
        return {
            "created": len(self.created),
            "updated": len(self.updated),
            "unchanged": self.unchanged,
            "families_created": len(self.new_families),
            "errors": self.error_count,
            "warnings": self.warning_count,
            "samples": self.samples,
            "committable": self.error_count == 0,
        }


def _plan(site, parsed):
    plan = _Plan(parsed)
    columns = parsed.columns
    for message in parsed.file_errors:
        _error_sample(plan.samples["errors"], {
            "row": None, "item_number": "", "description": "", "family": None, "message": message})
    if parsed.file_errors:
        return plan

    usable = [row for row in parsed.rows if not row.errors]
    products = _load_products(site, {row.item_number for row in usable})
    family_codes = {row.family for row in usable if row.family}
    families = _load_families(site, family_codes)
    family_names = {}
    for row in usable:
        if not row.family or row.family in families or row.family in family_names:
            continue
        named = row.family_description or row.family
        family_names[row.family] = named
    # A later valid row may carry the description. Prefer a named description.
    for row in usable:
        if row.family and row.family not in families and row.family_description:
            family_names[row.family] = row.family_description
    for code, name in sorted(family_names.items()):
        plan.new_families.append((code, name))
        _sample(plan.samples["new_families"], {"code": code, "description": name})

    for row in parsed.rows:
        for message in row.errors:
            _error_sample(plan.samples["errors"], {
                "row": row.line,
                "item_number": row.item_number,
                "description": row.description,
                "family": row.family or None,
                "message": message,
                **_row_sample_fields(row, columns),
            })
        for message in row.warnings:
            plan.warning_count += 1
            _sample(plan.samples["warnings"], {
                "row": row.line, "item_number": row.item_number, "message": message})
        if row.errors:
            continue
        family_id, family_warning = _family_for(row, families, family_names)
        if family_warning:
            plan.warning_count += 1
            row.warnings.append(family_warning)
            _sample(plan.samples["warnings"], {
                "row": row.line, "item_number": row.item_number, "message": family_warning})
        current = products.get(row.item_number)
        if current is None:
            active = True if row.active is None else row.active
            plan.created.append((row, family_id, active))
            _sample(plan.samples["new"], {
                "row": row.line,
                "item_number": row.item_number,
                "description": row.description,
                "family": row.family or None,
                "active": active,
                **_row_sample_fields(row, columns),
            })
            continue
        changes = _changes(row, current, family_id)
        if not changes:
            plan.unchanged += 1
            _sample(plan.samples["unchanged"], {
                "row": row.line, "item_number": row.item_number})
            continue
        plan.updated.append((row, current[0], family_id, changes))
        _sample(plan.samples["updates"], {
            "row": row.line, "item_number": row.item_number, "changes": changes})
    return plan


def _family_for(row, families, family_names):
    """A blank or omitted family does not change a product that already has one.

    ``_KEEP`` means "leave the stored family". A new product with no family is
    stored unassigned. A family code in the file is an explicit assignment.
    """
    del family_names
    if not row.family:
        return _KEEP, ""
    existing = families.get(row.family)
    if existing is None:
        return row.family, ""
    if row.family_description and row.family_description != existing[1]:
        return existing[0], (
            f"Family {row.family} already exists. Its description was not changed.")
    return existing[0], ""


_KEEP = object()


def _changes(row, current, family_id):
    (_pk, name, description, current_family, active, unit_cost, selling_price,
     current_uom) = current
    changes = []
    if description != row.description or name != short_name(row.description):
        changes.append("description")
    if family_id is not _KEEP and family_id != current_family:
        changes.append("family")
    if row.active is not None and row.active != active:
        changes.append("active")
    if row.unit_cost is not None and row.unit_cost != unit_cost:
        changes.append("unit_cost")
    if row.selling_price is not None and row.selling_price != selling_price:
        changes.append("selling_price")
    if row.unit_of_measure is not None and row.unit_of_measure != current_uom:
        changes.append("unit_of_measure")
    return changes


def _apply(site, plan, now):
    family_ids = {}
    if plan.new_families:
        created = [
            ProductFamily(site=site, code=code, name=name, is_active=True,
                          created_at=now, updated_at=now)
            for code, name in plan.new_families
        ]
        ProductFamily.objects.bulk_create(created, batch_size=1000)
        family_ids = {row.code: row.id for row in created}
    new_products = []
    for row, family_id, active in plan.created:
        new_products.append(Product(
            site=site,
            code=row.item_number,
            name=short_name(row.description),
            description=row.description,
            family_id=_family_id(family_id, family_ids),
            is_active=active,
            unit_cost=row.unit_cost,
            selling_price=row.selling_price,
            unit_of_measure=row.unit_of_measure or DEFAULT_UNIT_OF_MEASURE,
            created_at=now,
            updated_at=now,
        ))
    if new_products:
        Product.objects.bulk_create(new_products, batch_size=1000)
    changed = []
    for row, pk, family_id, changes in plan.updated:
        product = Product(id=pk, updated_at=now)
        fields = ["updated_at"]
        if "description" in changes:
            product.name = short_name(row.description)
            product.description = row.description
            fields += ["name", "description"]
        if "family" in changes:
            product.family_id = _family_id(family_id, family_ids)
            fields.append("family")
        if "active" in changes:
            product.is_active = row.active
            fields.append("is_active")
        if "unit_cost" in changes:
            product.unit_cost = row.unit_cost
            fields.append("unit_cost")
        if "selling_price" in changes:
            product.selling_price = row.selling_price
            fields.append("selling_price")
        if "unit_of_measure" in changes:
            product.unit_of_measure = row.unit_of_measure
            fields.append("unit_of_measure")
        changed.append((product, fields))
    if not changed:
        return
    # bulk_update needs one field list. Group by the field set.
    groups = {}
    for product, fields in changed:
        groups.setdefault(tuple(fields), []).append(product)
    for fields, products in groups.items():
        Product.objects.bulk_update(products, list(fields), batch_size=1000)


def _family_id(family_id, created_ids):
    if family_id is _KEEP or family_id is None:
        return None
    if isinstance(family_id, str):
        return created_ids[family_id]
    return family_id


def _payload(plan, checksum, file_name, audit=None, replay=False):
    body = {
        "file_name": file_name,
        "checksum": checksum,
        "replayed": replay,
        **plan.as_counts(),
    }
    if audit is not None:
        body.update({
            "id": str(audit.id),
            "status": audit.status,
            "started_at": audit.started_at.isoformat(),
            "finished_at": audit.finished_at.isoformat(),
            "imported_by": audit.imported_by.username,
        })
    return body


def _stored_payload(audit, replay):
    summary = audit.summary or {}
    samples = summary.get("samples") or {
        "new": [], "updates": [], "unchanged": [],
        "new_families": [], "errors": [], "warnings": [],
    }
    return {
        "id": str(audit.id),
        "file_name": audit.file_name,
        "checksum": audit.checksum,
        "status": audit.status,
        "started_at": audit.started_at.isoformat(),
        "finished_at": audit.finished_at.isoformat(),
        "imported_by": audit.imported_by.username,
        "created": audit.created_count,
        "updated": audit.updated_count,
        "unchanged": audit.unchanged_count,
        "families_created": audit.families_created_count,
        "errors": audit.error_count,
        "warnings": audit.warning_count,
        "samples": samples,
        "committable": audit.status == "completed",
        "replayed": replay,
    }


def preview_catalogue(*, uploaded):
    site = installation_site()
    raw, checksum = read_upload(uploaded)
    parsed = parse_catalogue(raw, file_name_of_safe(uploaded))
    plan = _plan(site, parsed)
    return _payload(plan, checksum, parsed.file_name)


def file_name_of_safe(uploaded):
    from apps.catalogue.csvimport import file_name_of
    return file_name_of(uploaded)


def commit_catalogue(*, user, uploaded, idempotency_key):
    key = _check_key(idempotency_key)
    site = installation_site()
    raw, checksum = read_upload(uploaded)
    file_name = file_name_of_safe(uploaded)
    started = timezone.now()
    try:
        with transaction.atomic():
            _lock_site(site.pk)
            existing = CatalogueImport.objects.filter(idempotency_key=key).first()
            if existing is not None:
                if existing.checksum != checksum:
                    raise ApiError(
                        "This idempotency key was already used for a different file.",
                        code="idempotency_conflict", status_code=409,
                        details={"field": "Idempotency-Key"})
                return _stored_payload(existing, replay=True), existing.status
            parsed = parse_catalogue(raw, file_name)
            plan = _plan(site, parsed)
            finished = timezone.now()
            status = "completed" if plan.error_count == 0 else "rejected"
            audit = CatalogueImport.objects.create(
                site=site,
                file_name=file_name,
                checksum=checksum,
                imported_by=user,
                idempotency_key=key,
                started_at=started,
                finished_at=finished,
                status=status,
                created_count=len(plan.created),
                updated_count=len(plan.updated),
                unchanged_count=plan.unchanged,
                families_created_count=len(plan.new_families),
                error_count=plan.error_count,
                warning_count=plan.warning_count,
                summary={"samples": plan.samples},
            )
            if status == "completed":
                _apply(site, plan, finished)
            return _payload(plan, checksum, file_name, audit, replay=False), status
    except IntegrityError as exc:
        existing = CatalogueImport.objects.filter(idempotency_key=key).first()
        if existing is None:
            raise
        if existing.checksum != checksum:
            raise ApiError(
                "This idempotency key was already used for a different file.",
                code="idempotency_conflict", status_code=409,
                details={"field": "Idempotency-Key"}) from exc
        return _stored_payload(existing, replay=True), existing.status
