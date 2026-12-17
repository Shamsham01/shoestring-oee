"""Master data write shapes for the organisation hierarchy API."""

from rest_framework import serializers

from apps.masterdata.models import AssemblyCell, Department, ProductionCell, Station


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


class ProductionCellSerializer(serializers.ModelSerializer):
    route_locked = serializers.BooleanField(read_only=True, default=False)

    class Meta:
        model = ProductionCell
        fields = ["id", "site", "area", "code", "name", "flow_mode", "is_active", "route_locked"]
        read_only_fields = ["id"]


class WorkstationWriteSerializer(serializers.ModelSerializer):
    area = serializers.PrimaryKeyRelatedField(
        source="cell", queryset=AssemblyCell.objects.all(), allow_null=True, required=False)

    def validate(self, attrs):
        parent = attrs.get("production_cell", getattr(self.instance, "production_cell", None))
        if parent is None:
            return attrs
        errors = {}
        if "cell" in attrs and attrs["cell"] != parent.area:
            errors["area"] = "The assembly area is inherited from the production cell."
        if "site" in attrs and attrs["site"] != parent.site:
            errors["site"] = "The site is inherited from the production cell."
        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    class Meta:
        model = Station
        fields = [
            "id", "site", "code", "name", "area", "is_active",
            "labour_cost_per_hour", "standard_manning", "production_cell", "step_sequence",
            "is_output_station",
        ]
        read_only_fields = ["id"]


class CellWorkstationSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=64, required=False)
    name = serializers.CharField(max_length=160, required=False)
    station_id = serializers.UUIDField(required=False)

    def validate(self, attrs):
        if attrs.keys() not in ({"station_id"}, {"code", "name"}):
            raise serializers.ValidationError("Send a code and name, or a station_id.")
        return attrs


class WorkstationOrderSerializer(serializers.Serializer):
    station_ids = serializers.ListField(child=serializers.UUIDField(), max_length=1000)
