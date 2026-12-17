"""Read-only Operator directory and production-cell snapshot."""

from rest_framework.response import Response

from apps.core.errors import ApiError
from apps.masterdata.models import ProductionCell, Station
from apps.orders.cockpit import cockpit, station_ref
from apps.orders.pull_views import ProductionView


def _cells(site):
    return (ProductionCell.objects.filter(
        site=site, area__site=site, area__is_active=True, is_active=True,
    ).select_related("site", "area").order_by("area__name", "name", "id"))


def _stations(site):
    return (Station.objects.filter(site=site, is_active=True)
            .select_related("site", "cell__department", "production_cell")
            .order_by("step_sequence", "name", "id"))


def _area_ref(area):
    return {"area_id": area.pk if area else None, "area_name": area.name if area else None}


def _cell_ref(cell):
    return {
        "id": cell.pk, "code": cell.code, "name": cell.name, "flow_mode": cell.flow_mode,
        **_area_ref(cell.area),
    }


class OperatorDirectoryView(ProductionView):
    def get(self, request):
        cells = {cell.pk: {**_cell_ref(cell), "stations": []} for cell in _cells(self.site)}
        standalone = []
        for station in _stations(self.site):
            group = cells.get(station.production_cell_id)
            if group is None:
                standalone.append({**station_ref(station), **_area_ref(station.cell)})
            else:
                group["stations"].append(station_ref(station))
        return Response({
            "cells": [cell for cell in cells.values() if cell["stations"]],
            "standalone_stations": standalone,
        })


class CellCockpitView(ProductionView):
    def get(self, request, cell_id):
        cell = _cells(self.site).filter(pk=cell_id).first()
        if cell is None:
            raise ApiError("Unknown production cell.", code="not_found", status_code=404)
        stations = list(_stations(self.site).filter(production_cell=cell))
        return Response({"cell": _cell_ref(cell), **cockpit(cell, stations)})
