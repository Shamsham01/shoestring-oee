"""JSON shapes for production orders. The service decides what is allowed."""

from rest_framework import serializers


def _whole_number(value):
    if isinstance(value, bool) or not isinstance(value, int):
        raise serializers.ValidationError("Must be a whole number.")
    return value


class CreateOrderSerializer(serializers.Serializer):
    order_number = serializers.CharField(max_length=64)
    product = serializers.UUIDField()
    planned_quantity = serializers.IntegerField(validators=[_whole_number])
    source = serializers.ChoiceField(choices=["MANUAL", "SYSTEM"], required=False, default="MANUAL")
    external_reference = serializers.CharField(required=False, allow_blank=True, max_length=120)
    due_date = serializers.DateField(required=False, allow_null=True)
    priority = serializers.IntegerField(required=False, default=0, validators=[_whole_number])


class ReviseOrderSerializer(serializers.Serializer):
    quantity = serializers.IntegerField(validators=[_whole_number])
    reason = serializers.CharField(max_length=200)
