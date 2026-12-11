"""Calendar write shapes. Instants are not accepted: shifts store local times."""

from rest_framework import serializers

from apps.calendar.models import (
    Break,
    CalendarAssignment,
    CalendarException,
    Holiday,
    Overtime,
    PlannedNonProduction,
    Shift,
    scope_level,
)


class _Level(serializers.ModelSerializer):
    level = serializers.SerializerMethodField()

    def get_level(self, obj):
        return scope_level(obj)


class ShiftSerializer(serializers.ModelSerializer):
    class Meta:
        model = Shift
        fields = [
            "id", "site", "name", "local_start", "local_end", "effective_from", "effective_to",
            "working_days", "rotation_anchor", "rotation_length", "rotation_on",
            "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class AssignmentSerializer(_Level, serializers.ModelSerializer):
    class Meta:
        model = CalendarAssignment
        fields = [
            "id", "site", "name", "shift", "department", "assembly_area", "workstation",
            "effective_from", "effective_to", "level", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "level", "created_at", "updated_at"]


class BreakSerializer(serializers.ModelSerializer):
    class Meta:
        model = Break
        fields = [
            "id", "site", "name", "shift", "local_start", "local_end",
            "effective_from", "effective_to", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class HolidaySerializer(_Level, serializers.ModelSerializer):
    class Meta:
        model = Holiday
        fields = [
            "id", "site", "name", "department", "assembly_area", "workstation",
            "effective_from", "effective_to", "level", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "level", "created_at", "updated_at"]


class OvertimeSerializer(_Level, serializers.ModelSerializer):
    class Meta:
        model = Overtime
        fields = [
            "id", "site", "name", "shift", "department", "assembly_area", "workstation",
            "local_start", "local_end", "effective_from", "effective_to", "working_days",
            "level", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "level", "created_at", "updated_at"]


class NonProductionSerializer(_Level, serializers.ModelSerializer):
    class Meta:
        model = PlannedNonProduction
        fields = [
            "id", "site", "name", "shift", "department", "assembly_area", "workstation",
            "local_start", "local_end", "effective_from", "effective_to", "working_days",
            "level", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "level", "created_at", "updated_at"]


class ExceptionSerializer(_Level, serializers.ModelSerializer):
    class Meta:
        model = CalendarException
        fields = [
            "id", "site", "name", "kind", "shift", "department", "assembly_area", "workstation",
            "local_start", "local_end", "effective_from", "effective_to", "working_days",
            "level", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "level", "created_at", "updated_at"]
