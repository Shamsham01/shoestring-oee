"""Manning API. Planning writes never update actual attendance or job state."""

from zoneinfo import ZoneInfo

from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsAndonViewer, IsSupervisor
from apps.catalogue.services import installation_site

from . import services


class ManningInput(serializers.Serializer):
    def to_internal_value(self, data):
        if hasattr(data, "keys") and set(data) - set(self.fields):
            unknown = sorted(set(data) - set(self.fields))
            raise serializers.ValidationError({key: "Unknown field." for key in unknown})
        return super().to_internal_value(data)


class PlanInput(ManningInput):
    date = serializers.DateField()
    shift = serializers.UUIDField(required=False, allow_null=True)


class CopyInput(PlanInput):
    source_date = serializers.DateField(required=False)
    source_shift = serializers.UUIDField(required=False, allow_null=True)

    def validate(self, attrs):
        if "source_date" in attrs and attrs["source_date"] > attrs["date"]:
            raise serializers.ValidationError({
                "source_date": "Choose the same or an earlier date.",
            })
        return attrs


class AssignmentInput(ManningInput):
    plan = serializers.UUIDField()
    workstation = serializers.UUIDField()
    operator = serializers.IntegerField(min_value=1)
    start_time = serializers.TimeField()
    end_time = serializers.TimeField()
    note = serializers.CharField(max_length=80, allow_blank=True, required=False)


class SplitInput(ManningInput):
    workstation = serializers.UUIDField()
    start_time = serializers.TimeField()


class ShiftFilter(serializers.UUIDField):
    def to_internal_value(self, value):
        return None if value == "none" else super().to_internal_value(value)


class PlanFilter(ManningInput):
    date = serializers.DateField(required=False)
    shift = ShiftFilter(allow_null=True, required=False)


class LiveFilter(PlanFilter):
    department = serializers.UUIDField(required=False)
    area = serializers.UUIDField(required=False)
    workstation = serializers.UUIDField(required=False)


class AssignmentFilter(LiveFilter):
    plan = serializers.UUIDField(required=False)


class OptionsFilter(ManningInput):
    date = serializers.DateField(required=False)


def _parse(serializer, data, *, partial=False):
    inputs = serializer(data=data, partial=partial)
    inputs.is_valid(raise_exception=True)
    return inputs.validated_data


def _query(serializer, request):
    return _parse(serializer, request.query_params.dict())


class _Manning(APIView):
    permission_classes = [IsAuthenticated, IsSupervisor]


class ManningOptionsView(_Manning):
    def get(self, request):
        site = installation_site()
        query = _query(OptionsFilter, request)
        return Response(services.options(site, query.get("date") or services.today(site)))


class ManningPlansView(_Manning):
    def get(self, request):
        site = installation_site()
        query = _query(PlanFilter, request)
        rows = services.plans(site)
        rows = rows.filter(date=query.get("date") or services.today(site))
        if "shift" in query:
            rows = rows.filter(shift_id=query["shift"])
        return Response([services.plan_ref(row) for row in rows])

    def post(self, request):
        site = installation_site()
        row = services.save_plan(site, _parse(PlanInput, request.data))
        return Response(services.plan_ref(row), status=201)


class ManningPlanView(_Manning):
    def get(self, request, plan_id):
        return Response(services.plan_ref(services.plan_for(installation_site(), plan_id)))

    def patch(self, request, plan_id):
        site = installation_site()
        row = services.save_plan(site, _parse(PlanInput, request.data, partial=True), pk=plan_id)
        return Response(services.plan_ref(row))

    def delete(self, request, plan_id):
        services.delete_plan(installation_site(), plan_id)
        return Response(status=204)


class ManningCopyView(_Manning):
    def post(self, request):
        site = installation_site()
        row = services.copy_plan(site, _parse(CopyInput, request.data))
        return Response(services.plan_ref(row), status=201)


class ManningAssignmentsView(_Manning):
    def get(self, request):
        site = installation_site()
        query = _query(AssignmentFilter, request)
        station_ids = services.stations(site, query, include_inactive=True).values_list(
            "id", flat=True)
        rows = services.assignments(site).filter(workstation_id__in=station_ids)
        if "plan" in query:
            rows = rows.filter(plan=services.plan_for(site, query["plan"]))
        if "date" in query or "plan" not in query:
            rows = rows.filter(plan__date=query.get("date") or services.today(site))
        if "shift" in query:
            rows = rows.filter(plan__shift_id=query["shift"])
        zone = ZoneInfo(site.time_zone)
        return Response([services.assignment_ref(row, zone) for row in rows])

    def post(self, request):
        site = installation_site()
        row = services.save_assignment(site, _parse(AssignmentInput, request.data))
        return Response(services.assignment_ref(row, ZoneInfo(site.time_zone)), status=201)


class ManningAssignmentView(_Manning):
    def get(self, request, assignment_id):
        site = installation_site()
        row = services.assignment_for(site, assignment_id)
        return Response(services.assignment_ref(row, ZoneInfo(site.time_zone)))

    def patch(self, request, assignment_id):
        site = installation_site()
        row = services.save_assignment(
            site, _parse(AssignmentInput, request.data, partial=True), pk=assignment_id)
        return Response(services.assignment_ref(row, ZoneInfo(site.time_zone)))

    def delete(self, request, assignment_id):
        services.delete_assignment(installation_site(), assignment_id)
        return Response(status=204)


class ManningSplitView(_Manning):
    def post(self, request, assignment_id):
        site = installation_site()
        row = services.split_assignment(site, assignment_id, _parse(SplitInput, request.data))
        return Response(services.assignment_ref(row, ZoneInfo(site.time_zone)), status=201)


class ManningLiveView(APIView):
    permission_classes = [IsAuthenticated, IsAndonViewer]
    http_method_names = ["get", "head", "options"]

    def get(self, request):
        return Response(services.live(installation_site(), _query(LiveFilter, request)))
