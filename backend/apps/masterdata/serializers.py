"""Master data write shapes for the organisation hierarchy API."""

from rest_framework import serializers

from apps.masterdata.models import AssemblyCell, Department, Station


class DepartmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Department
        fields = ["id", "site", "code", "name", "is_active", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class AreaSerializer(serializers.ModelSerializer):
    department = serializers.PrimaryKeyRelatedField(
        queryset=Department.objects.all(), allow_null=True, required=False)

    class Meta:
        model = AssemblyCell
        fields = [
            "id", "site", "code", "name", "department", "is_active", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class WorkstationWriteSerializer(serializers.ModelSerializer):
    area = serializers.PrimaryKeyRelatedField(
        source="cell", queryset=AssemblyCell.objects.all(), allow_null=True, required=False)

    class Meta:
        model = Station
        fields = [
            "id", "site", "code", "name", "area", "is_active",
            "labour_cost_per_hour", "standard_manning",
        ]
        read_only_fields = ["id"]
