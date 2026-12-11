"""Request bodies for participation commands.

The server assigns the operator, the actual times, and the data-quality status.
A client cannot send a shift definition.
"""

from rest_framework import serializers


class StartSerializer(serializers.Serializer):
    workstation = serializers.UUIDField()
    shift = serializers.UUIDField()


class JoinSerializer(serializers.Serializer):
    job = serializers.UUIDField()
    workstation = serializers.UUIDField(required=False)


class LeaveSerializer(serializers.Serializer):
    job = serializers.UUIDField()


class ReconcileSerializer(serializers.Serializer):
    interval_id = serializers.UUIDField()
    ended_at = serializers.DateTimeField(required=False)
