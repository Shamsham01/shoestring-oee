"""Request and response shapes for the production API.

The command services decide what is allowed. These serializers only check that
the JSON has the right types, and they reject fields the client must not set.
"""

from rest_framework import serializers


def _whole_number(value):
    if isinstance(value, bool) or not isinstance(value, int):
        raise serializers.ValidationError("Must be a whole number.")
    return value


def _json_bool(value):
    if not isinstance(value, bool):
        raise serializers.ValidationError("Must be a JSON boolean.")
    return value


class QuantitySerializer(serializers.Serializer):
    method = serializers.ChoiceField(choices=["ADDITIONAL", "CUMULATIVE"])
    value = serializers.IntegerField(validators=[_whole_number])


class CreateJobSerializer(serializers.Serializer):
    job_number = serializers.CharField(max_length=64)
    product = serializers.UUIDField()
    operation = serializers.UUIDField()
    station = serializers.UUIDField()
    cell = serializers.UUIDField(required=False, allow_null=True)
    quantity_mode = serializers.ChoiceField(choices=["SINGLE_UNIT", "BATCH"])
    planned_quantity = serializers.IntegerField(
        required=False, allow_null=True, validators=[_whole_number])
    external_reference = serializers.CharField(required=False, allow_blank=True, max_length=120)
    order = serializers.UUIDField(required=False, allow_null=True)


class ScanCreateSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=64)
    station = serializers.UUIDField()
    target = serializers.ChoiceField(choices=["item", "order"])
    product = serializers.UUIDField(required=False, allow_null=True)
    order = serializers.UUIDField(required=False, allow_null=True)
    operation = serializers.UUIDField(required=False, allow_null=True)
    planned_quantity = serializers.IntegerField(
        required=False, allow_null=True, validators=[_whole_number])


class ScheduleAddSerializer(serializers.Serializer):
    workstation = serializers.UUIDField()
    job = serializers.UUIDField()


class ScheduleReorderSerializer(serializers.Serializer):
    workstation = serializers.UUIDField()
    entries = serializers.ListField(child=serializers.UUIDField(), allow_empty=True)


class RevisePlanSerializer(serializers.Serializer):
    quantity = serializers.IntegerField(validators=[_whole_number])
    reason = serializers.CharField(max_length=200)


class SplitJobSerializer(serializers.Serializer):
    """Split remaining plan. Quantity and workstation default in the service."""

    reason = serializers.CharField(max_length=200)
    split_quantity = serializers.IntegerField(
        required=False, allow_null=True, validators=[_whole_number])
    target_workstation_id = serializers.UUIDField(required=False, allow_null=True)


class StartSerializer(serializers.Serializer):
    station = serializers.UUIDField(required=False)
    workstation_id = serializers.UUIDField(required=False)
    job = serializers.UUIDField()
    trigger = serializers.ChoiceField(choices=["MANUAL", "SCAN"], default="MANUAL")
    occurred_at = serializers.DateTimeField(required=False, allow_null=True)

    def validate(self, attrs):
        station = attrs.get("station")
        workstation = attrs.get("workstation_id")
        if station is None and workstation is None:
            raise serializers.ValidationError("A workstation is required.")
        if station is not None and workstation is not None and station != workstation:
            raise serializers.ValidationError(
                "station and workstation_id must name the same workstation.")
        attrs["station"] = station or workstation
        return attrs


class SessionSerializer(serializers.Serializer):
    session = serializers.UUIDField()
    occurred_at = serializers.DateTimeField(required=False, allow_null=True)


class ResumeSerializer(serializers.Serializer):
    """Resume a paused session. A different workstation is refused.

    Transfer of a suspended job is ``POST /production/start/`` with
    ``workstation_id``. Resume does not move the session.
    """

    session = serializers.UUIDField()
    workstation_id = serializers.UUIDField(required=False, allow_null=True)
    occurred_at = serializers.DateTimeField(required=False, allow_null=True)


class SuspendSerializer(serializers.Serializer):
    session = serializers.UUIDField()
    reason = serializers.UUIDField(required=False, allow_null=True)
    reason_text = serializers.CharField(required=False, allow_blank=True, max_length=200)
    occurred_at = serializers.DateTimeField(required=False, allow_null=True)

    def validate(self, attrs):
        reason = attrs.get("reason")
        text = (attrs.get("reason_text") or "").strip()
        if reason is None and not text:
            raise serializers.ValidationError(
                "A reason or reason_text is required to suspend the job.")
        if text:
            attrs["reason_text"] = text
        return attrs


class PauseReasonSerializer(serializers.Serializer):
    session = serializers.UUIDField()
    pause_event = serializers.UUIDField()
    reason = serializers.UUIDField()
    occurred_at = serializers.DateTimeField(required=False, allow_null=True)


class QuantityCommandSerializer(serializers.Serializer):
    session = serializers.UUIDField()
    method = serializers.ChoiceField(choices=["ADDITIONAL", "CUMULATIVE"])
    value = serializers.IntegerField(validators=[_whole_number])
    context = serializers.ChoiceField(
        choices=["DURING_JOB", "HANDOVER"], required=False, default="DURING_JOB")
    confirm_over_production = serializers.BooleanField(
        required=False, default=False, validators=[_json_bool])
    occurred_at = serializers.DateTimeField(required=False, allow_null=True)


class CompleteSerializer(serializers.Serializer):
    session = serializers.UUIDField()
    final_quantity = QuantitySerializer(required=False, allow_null=True)
    short_close_reason = serializers.CharField(required=False, allow_blank=True, max_length=200)
    confirm_over_production = serializers.BooleanField(
        required=False, default=False, validators=[_json_bool])
    occurred_at = serializers.DateTimeField(required=False, allow_null=True)


class EventSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    event_type = serializers.CharField()
    occurred_at = serializers.DateTimeField()
    received_at = serializers.DateTimeField()
    sequence = serializers.IntegerField()
    command_id = serializers.UUIDField(allow_null=True)
    command_index = serializers.IntegerField(allow_null=True)
    job_sequence = serializers.IntegerField(allow_null=True)
    station_sequence = serializers.IntegerField(allow_null=True)
    session_id = serializers.UUIDField(allow_null=True)
    station = serializers.UUIDField(allow_null=True)
    station_code = serializers.CharField(allow_null=True)
    station_name = serializers.CharField(allow_null=True)
    operator_id = serializers.IntegerField(allow_null=True)
    operator_name = serializers.CharField(allow_null=True)
    reason = serializers.UUIDField(allow_null=True)
    reason_code = serializers.CharField(allow_null=True)
    reason_name = serializers.CharField(allow_null=True)
    quantity = serializers.IntegerField(allow_null=True)
    quantity_category = serializers.CharField(allow_null=True)
    quantity_method = serializers.CharField(allow_null=True)
    quantity_entered = serializers.IntegerField(allow_null=True)
    supersedes = serializers.UUIDField(allow_null=True)
    client_occurred_at = serializers.CharField(allow_null=True)
    batch_complete = serializers.BooleanField(required=False)


class SessionStateSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    job = serializers.UUIDField()
    station = serializers.UUIDField()
    state = serializers.CharField()
    started_at = serializers.DateTimeField()
    ended_at = serializers.DateTimeField(allow_null=True)
    end_reason = serializers.CharField()


class OpenPauseSerializer(serializers.Serializer):
    pause_event = serializers.UUIDField()
    started_at = serializers.DateTimeField()
    classification = serializers.CharField()
    classification_status = serializers.CharField()
    reason = serializers.UUIDField(allow_null=True)
    reason_code = serializers.CharField(allow_null=True)
    reason_name = serializers.CharField(allow_null=True)


class JobSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    job_number = serializers.CharField()
    site = serializers.UUIDField()
    product = serializers.UUIDField()
    product_code = serializers.CharField()
    product_name = serializers.CharField()
    product_unit_of_measure = serializers.CharField()
    operation = serializers.UUIDField()
    operation_code = serializers.CharField()
    operation_name = serializers.CharField()
    cell = serializers.UUIDField(allow_null=True)
    station = serializers.UUIDField(allow_null=True)
    station_code = serializers.CharField(allow_null=True)
    station_name = serializers.CharField(allow_null=True)
    quantity_mode = serializers.CharField()
    planned_quantity = serializers.IntegerField()
    external_reference = serializers.CharField()
    status = serializers.CharField()
    processed_total = serializers.IntegerField()
    current_planned_quantity = serializers.IntegerField()
    current_session = serializers.UUIDField(allow_null=True)
    current_session_status = serializers.CharField(allow_null=True)
    open_pause = OpenPauseSerializer(allow_null=True)
    short_closed = serializers.BooleanField()
    over_produced = serializers.BooleanField()
    quality_policy = serializers.CharField()
    quality_policy_version = serializers.CharField()
    quality_policy_effective_at = serializers.DateTimeField()
    order = serializers.UUIDField(allow_null=True)
    order_number = serializers.CharField(allow_null=True)
    step_sequence = serializers.IntegerField(allow_null=True)


class CommandResponseSerializer(serializers.Serializer):
    events = EventSerializer(many=True)
    session = SessionStateSerializer(allow_null=True)
    job = JobSerializer()


class HierarchyRefSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    code = serializers.CharField()
    name = serializers.CharField()


class StationSerializer(serializers.Serializer):
    production_cell = serializers.DictField(allow_null=True)
    step_sequence = serializers.IntegerField(allow_null=True)
    is_output_station = serializers.BooleanField()

    id = serializers.UUIDField()
    code = serializers.CharField()
    name = serializers.CharField()
    site = serializers.UUIDField()
    cell = serializers.UUIDField(allow_null=True)
    area = serializers.UUIDField(allow_null=True)
    is_active = serializers.BooleanField(required=False)
    standard_manning = serializers.DecimalField(
        max_digits=5, decimal_places=2, allow_null=True, required=False)
    site_detail = HierarchyRefSerializer(required=False, allow_null=True)
    department = HierarchyRefSerializer(required=False, allow_null=True)
    area_detail = serializers.JSONField(required=False, allow_null=True)
    current_session = SessionStateSerializer(allow_null=True)


class StationDetailSerializer(StationSerializer):
    unfinished_jobs = JobSerializer(many=True)


class CatalogueSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    code = serializers.CharField()
    name = serializers.CharField()
    site = serializers.UUIDField()
    quantity_mode = serializers.CharField(required=False)
    barcode = serializers.CharField(required=False, allow_blank=True)
    unit_of_measure = serializers.CharField(required=False)


class ReasonCodeSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    code = serializers.CharField()
    name = serializers.CharField()
    description = serializers.CharField()
    category = serializers.CharField()
    kind = serializers.CharField()
    classification = serializers.CharField()
    operator_selectable = serializers.BooleanField()
    site = serializers.UUIDField()


class InterruptionReasonSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    code = serializers.CharField()
    name = serializers.CharField()
    description = serializers.CharField()
    category = serializers.CharField()
    classification = serializers.CharField()


class InterruptionEventsSerializer(serializers.Serializer):
    pause = serializers.UUIDField()
    reason = serializers.UUIDField(allow_null=True)
    close = serializers.UUIDField(allow_null=True)


class InterruptionSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    job = serializers.UUIDField()
    job_number = serializers.CharField()
    workstation = serializers.UUIDField()
    workstation_code = serializers.CharField()
    session = serializers.UUIDField()
    started_at = serializers.DateTimeField()
    ended_at = serializers.DateTimeField(allow_null=True)
    duration_seconds = serializers.IntegerField()
    reason = InterruptionReasonSerializer(allow_null=True)
    classification = serializers.CharField()
    classification_status = serializers.CharField()
    data_quality = serializers.CharField()
    late = serializers.BooleanField()
    counts_as_scheduled_non_production = serializers.BooleanField()
    events = InterruptionEventsSerializer()


class InterruptionSummaryRowSerializer(serializers.Serializer):
    id = serializers.UUIDField(allow_null=True)
    code = serializers.CharField()
    name = serializers.CharField()
    seconds = serializers.IntegerField()
    count = serializers.IntegerField()


class InterruptionSummarySerializer(serializers.Serializer):
    as_of = serializers.DateTimeField()
    interruption_seconds = serializers.IntegerField()
    by_reason = InterruptionSummaryRowSerializer(many=True)
    unclassified_count = serializers.IntegerField()
    data_quality = serializers.DictField(child=serializers.IntegerField())
    scheduled_non_production_seconds = serializers.IntegerField()


class TimeAccountSerializer(serializers.Serializer):
    as_of = serializers.DateTimeField()
    production_elapsed_seconds = serializers.IntegerField()
    recorded_interruption_seconds = serializers.IntegerField()
    net_productive_seconds = serializers.IntegerField()
    scheduled_non_production_seconds = serializers.IntegerField()
    open_interruption = serializers.BooleanField()
