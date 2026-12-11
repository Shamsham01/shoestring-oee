"""Target Learning HTTP API.

Operators can read learning progress and mark rework time. Supervisors review
flags and approve a proposed standard. The responses do not include OEE or a
performance figure, and they do not resolve a standard.
"""

from django.utils.dateparse import parse_datetime
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsProduction, IsSupervisor
from apps.core.errors import ApiError
from apps.jobs.models import ProductionJob
from apps.jobs.views import _actor, _key, _object, _require_single_site
from apps.standards.models import ReworkInterval
from apps.standards.reads import job_status, review_board
from apps.standards.services import (
    approve_proposal,
    end_rework_time,
    review_observation,
    start_rework_time,
)


class _Production(APIView):
    permission_classes = [IsAuthenticated, IsProduction]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        _require_single_site()


class _Supervisor(APIView):
    permission_classes = [IsAuthenticated, IsSupervisor]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        _require_single_site()


class JobLearningView(_Production):
    def get(self, request, job_id):
        job = ProductionJob.objects.filter(pk=job_id).first()
        if job is None:
            raise ApiError("Unknown job.", code="not_found", status_code=404,
                           details={"field": "job"})
        return Response(job_status(job))


class ReworkTimeStartView(_Production):
    def post(self, request):
        data = _object(request, ("session", "occurred_at"))
        if "session" not in data:
            raise ApiError("session is required.", code="validation_error", status_code=400,
                           details={"field": "session"})
        result = start_rework_time(
            actor=_actor(request), idempotency_key=_key(request), session_id=data["session"],
            occurred_at=_occurred_at(data))
        return _rework_response(result)


class ReworkTimeEndView(_Production):
    def post(self, request):
        data = _object(request, ("session", "occurred_at"))
        if "session" not in data:
            raise ApiError("session is required.", code="validation_error", status_code=400,
                           details={"field": "session"})
        result = end_rework_time(
            actor=_actor(request), idempotency_key=_key(request), session_id=data["session"],
            occurred_at=_occurred_at(data))
        return _rework_response(result)


class LearningReviewView(_Supervisor):
    def get(self, request):
        unknown = set(request.query_params) - {"workstation", "area"}
        if unknown:
            raise ApiError("Unknown filter.", code="validation_error", status_code=400,
                           details={"fields": sorted(unknown)})
        return Response(review_board(
            workstation_id=request.query_params.get("workstation") or None,
            area_id=request.query_params.get("area") or None,
        ))


class ObservationReviewView(_Supervisor):
    def post(self, request, observation_id):
        data = _object(request, ("flag", "decision", "reason"))
        reason = data.get("reason") or ""
        review, created = review_observation(
            actor=_actor(request), idempotency_key=_key(request),
            observation_id=observation_id, flag=data.get("flag"),
            decision=data.get("decision"), reason=reason)
        response = Response({
            "review": {
                "id": str(review.id),
                "observation_id": str(review.observation_id),
                "flag": review.flag,
                "decision": review.decision,
            },
        }, status=201 if created else 200)
        if not created:
            response["Idempotent-Replayed"] = "true"
        return response


class ProposalApproveView(_Supervisor):
    def post(self, request, proposal_id):
        _object(request, ())
        version, created = approve_proposal(
            actor=_actor(request), idempotency_key=_key(request), proposal_id=proposal_id)
        response = Response({
            "version": {
                "id": str(version.id),
                "version_number": version.version_number,
                "cycle_seconds": f"{version.cycle_milliseconds / 1000:.3f}",
                "effective_from": version.effective_from.isoformat(),
                "policy": version.policy,
            },
        }, status=201 if created else 200)
        if not created:
            response["Idempotent-Replayed"] = "true"
        return response


def _occurred_at(data):
    if "occurred_at" not in data or data["occurred_at"] is None:
        return None
    value = data["occurred_at"]
    parsed = parse_datetime(value) if isinstance(value, str) else None
    if parsed is None or parsed.tzinfo is None:
        raise ApiError("occurred_at must be a timezone-aware time.", code="validation_error",
                       status_code=400, details={"field": "occurred_at"})
    return parsed


def _rework_response(result):
    event = result.events[-1]
    payload = event.payload or {}
    start_id = payload.get("start_event_id") or str(event.id)
    row = ReworkInterval.objects.filter(start_event_id=start_id).first()
    body = {"rework_time": None}
    if row is not None:
        body = {"rework_time": {
            "id": str(row.id),
            "session": str(row.session_id),
            "started_at": row.started_at.isoformat(),
            "ended_at": None if row.ended_at is None else row.ended_at.isoformat(),
        }}
    response = Response(body, status=201 if result.created else 200)
    if not result.created:
        response["Idempotent-Replayed"] = "true"
    return response
