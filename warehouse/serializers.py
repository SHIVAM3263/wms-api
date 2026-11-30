import re

from rest_framework import serializers

from .models import Location, Movement, OccupancySnapshot, Pallet, Shuttle

PALLET_NUMBER_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,31}$")
BARCODE_RE = re.compile(r"^[A-Z0-9-]{4,64}$")
MAX_QUANTITY = 100_000


class PalletSerializer(serializers.ModelSerializer):
    location = serializers.CharField(source="location.code", read_only=True)
    loaded_by = serializers.CharField(source="loaded_by.username", default=None, read_only=True)
    unloaded_by = serializers.CharField(source="unloaded_by.username", default=None, read_only=True)

    class Meta:
        model = Pallet
        fields = [
            "id", "pallet_number", "barcode", "product_name", "quantity", "location", "status",
            "loaded_at", "loaded_by", "unloaded_at", "unloaded_by",
        ]
        read_only_fields = fields


class LoadSerializer(serializers.Serializer):
    """Input validation for Load. Identifiers are normalised to upper case so
    'pl-001' and 'PL-001' are treated as the same pallet."""

    pallet_number = serializers.CharField(max_length=32)
    barcode = serializers.CharField(max_length=64)
    product_name = serializers.CharField(max_length=120)
    quantity = serializers.IntegerField(min_value=1, max_value=MAX_QUANTITY)
    location = serializers.CharField(max_length=2)

    def validate_pallet_number(self, value: str) -> str:
        value = value.strip().upper()
        if not PALLET_NUMBER_RE.match(value):
            raise serializers.ValidationError(
                "Use 1-32 letters, digits, '-' or '_' (starting with a letter or digit)."
            )
        return value

    def validate_barcode(self, value: str) -> str:
        value = value.strip().upper()
        if not BARCODE_RE.match(value):
            raise serializers.ValidationError("Use 4-64 letters, digits or '-', without spaces.")
        return value

    def validate_product_name(self, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise serializers.ValidationError("Product name is required.")
        if any(ord(ch) < 32 for ch in value):
            raise serializers.ValidationError("Product name contains invalid characters.")
        return value

    def validate_quantity(self, value):
        if isinstance(self.initial_data.get("quantity"), bool):
            raise serializers.ValidationError("A valid integer is required.")
        return value

    def validate_location(self, value: str) -> str:
        return value.strip().upper()


class UnloadSerializer(serializers.Serializer):
    location = serializers.CharField(max_length=2)
    pallet_id = serializers.IntegerField(required=False, allow_null=True)

    def validate_location(self, value: str) -> str:
        return value.strip().upper()


class LocationStateSerializer(serializers.ModelSerializer):
    """A map cell. `pallet` is attached by the view (None when free)."""

    pallet = serializers.SerializerMethodField()

    class Meta:
        model = Location
        fields = ["code", "column", "row", "kind", "pallet"]

    def get_pallet(self, obj):
        pallet = self.context["occupancy"].get(obj.id)
        return PalletSerializer(pallet).data if pallet else None


class MovementSerializer(serializers.ModelSerializer):
    location = serializers.CharField(source="location.code")
    pallet_number = serializers.CharField(source="pallet.pallet_number")
    product_name = serializers.CharField(source="pallet.product_name")
    performed_by = serializers.CharField(source="performed_by_username")
    shuttle = serializers.CharField(source="shuttle.identifier", default=None)

    class Meta:
        model = Movement
        fields = ["id", "kind", "pallet", "pallet_number", "product_name", "location", "shuttle",
                  "performed_by", "occupied_after", "created_at"]


class ShuttleSerializer(serializers.ModelSerializer):
    status_label = serializers.CharField(source="get_status_display")
    can_operate = serializers.BooleanField()

    class Meta:
        model = Shuttle
        fields = ["identifier", "status", "status_label", "battery_percent", "can_operate",
                  "last_operation_at", "updated_at"]


class SnapshotSerializer(serializers.ModelSerializer):
    class Meta:
        model = OccupancySnapshot
        fields = ["date", "occupied", "free", "source"]
