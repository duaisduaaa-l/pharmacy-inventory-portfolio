"""Input checks for Settings and Delete history."""
import re

from rest_framework import serializers

from .history import WHAT, WHEN
from .models import StoreSettings, System, store_label


GSTIN_FORMAT = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z[A-Z\d]$")
GSTIN_MESSAGE = "Enter the GSTIN as 15 letters and numbers, like 22AAAAA0000A1Z5, or leave it empty."


class GstinField(serializers.CharField):
    """Optional. Spaces are dropped and letters are made capital, so "22aaaaa0000a1z5" and "22 AAAAA 0000 A 1Z5" are accepted."""

    def __init__(self, **kwargs):
        super().__init__(required=False, allow_blank=True, **kwargs)

    def to_internal_value(self, data):
        value = re.sub(r"\s", "", super().to_internal_value(data)).upper()
        if value and not GSTIN_FORMAT.match(value):
            raise serializers.ValidationError(GSTIN_MESSAGE)
        return value


class ClinicSerializer(serializers.Serializer):
    """Store details printed at the top of every bill. (The screens call the owner's name "doctor" internally.)"""

    name = serializers.CharField(max_length=100, error_messages={"required": "Enter the store name.", "blank": "Enter the store name."})
    doctor = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    address = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    # The licence number of the Homeopathic store. (This part of the answer is the main store, which is the Homeopathic one.)
    licence = serializers.CharField(max_length=100, required=False, allow_blank=True)
    gstin = GstinField()
    footer = serializers.CharField(max_length=150, required=False, allow_blank=True)


class StoreEntrySerializer(serializers.Serializer):
    """The details of one store: name, phone, address and licence number. A key that is left out stays as it is."""

    system = serializers.ChoiceField(choices=System.values, error_messages={"invalid_choice": "Choose one of the four stores.", "required": "Choose the store."})
    name = serializers.CharField(max_length=100, allow_blank=True)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True)
    address = serializers.CharField(max_length=255, required=False, allow_blank=True)
    licence = serializers.CharField(max_length=100, required=False, allow_blank=True)
    gstin = GstinField()
    footer = serializers.CharField(max_length=150, required=False, allow_blank=True)

    def validate(self, data):
        if not data["name"].strip():
            raise serializers.ValidationError({"name": f"Enter the name of the {store_label(data['system'])} store."})
        return data


class SettingsPartSerializer(serializers.Serializer):
    expiryDays = serializers.IntegerField(min_value=1, max_value=365, required=False, error_messages={
        "invalid": "Enter days between 1 and 365", "min_value": "Enter days between 1 and 365", "max_value": "Enter days between 1 and 365"})
    billPaper = serializers.ChoiceField(choices=StoreSettings.PaperSize.values, required=False,
                                        error_messages={"invalid_choice": "Choose a bill paper size."})


class StoreUpdateSerializer(serializers.Serializer):
    """Any of the three parts can be sent on its own: store details, settings, or just the theme."""

    clinic = ClinicSerializer(required=False)
    stores = StoreEntrySerializer(many=True, required=False)
    settings = SettingsPartSerializer(required=False)
    theme = serializers.ChoiceField(choices=StoreSettings.Theme.values, required=False,
                                    error_messages={"invalid_choice": "Choose one of the app colours."})

    def validate_stores(self, entries):
        systems = [e["system"] for e in entries]
        if len(set(systems)) != len(systems):
            raise serializers.ValidationError("Each store can be sent only once.")
        return entries


class HistorySerializer(serializers.Serializer):
    what = serializers.ChoiceField(choices=WHAT, error_messages={"invalid_choice": "Choose what to delete.", "required": "Choose what to delete."})
    when = serializers.ChoiceField(choices=WHEN, error_messages={"invalid_choice": "Choose which period to delete.", "required": "Choose which period to delete."})
    start = serializers.DateField(source="from", required=False, allow_null=True, default=None, error_messages={"invalid": "Pick a valid From date"})
    end = serializers.DateField(source="to", required=False, allow_null=True, default=None, error_messages={"invalid": "Pick a valid To date"})
    confirm = serializers.BooleanField(required=False, default=False)
