from rest_framework import serializers

from .base import BaseSerializer
from plane.db.models import AnalyticView
from plane.utils.analytics_plot import (
    VALID_ANALYTICS_XAXIS_SEGMENT,
    VALID_ANALYTICS_YAXIS,
)
from plane.utils.issue_filters import issue_filters


class AnalyticViewSerializer(BaseSerializer):
    class Meta:
        model = AnalyticView
        fields = "__all__"
        read_only_fields = [
            "workspace",
            "query",
        ]

    def validate_query_dict(self, value):
        # The axes of a saved view are used as column references when it
        # is opened: accept only the names the analytics page offers
        if not isinstance(value, dict):
            raise serializers.ValidationError("query_dict should be an object")
        for key in ("x_axis", "segment"):
            if value.get(key) and value[key] not in VALID_ANALYTICS_XAXIS_SEGMENT:
                raise serializers.ValidationError(f"Invalid {key}")
        if value.get("y_axis") and value["y_axis"] not in VALID_ANALYTICS_YAXIS:
            raise serializers.ValidationError("Invalid y_axis")
        return value

    def create(self, validated_data):
        query_params = validated_data.get("query_dict", {})
        if bool(query_params):
            validated_data["query"] = issue_filters(query_params, "POST")
        else:
            validated_data["query"] = {}
        return AnalyticView.objects.create(**validated_data)

    def update(self, instance, validated_data):
        query_params = validated_data.get("query_data", {})
        if bool(query_params):
            validated_data["query"] = issue_filters(query_params, "POST")
        else:
            validated_data["query"] = {}
        validated_data["query"] = issue_filters(query_params, "PATCH")
        return super().update(instance, validated_data)
