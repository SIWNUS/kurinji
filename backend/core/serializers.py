"""Turns a resource into a DRF serializer for input checks and the API reference."""
from functools import cache

from rest_framework import serializers

from .fields import EncryptedField


class Relaxed(serializers.ModelSerializer):
    """Uniqueness across several columns is left to the database, because owner fields are filled in later."""

    def get_unique_together_validators(self):
        return []

    def get_unique_for_date_validators(self):
        return []


Relaxed.serializer_field_mapping = {**serializers.ModelSerializer.serializer_field_mapping, EncryptedField: serializers.CharField}


@cache
def serializer_for(key):
    from .resources import REGISTRY

    r = REGISTRY[key]
    writable = [n for n in r.field_names if r.fields[n].editable and n not in r.readonly and n not in ("id", "created_at") and not (r.workflow and n == "status")]
    read = [n for n in r.field_names if n not in writable]
    extra = {}
    for n in writable:
        f = r.fields[n]
        if n == r.emp_path:
            extra[n] = {"required": False}
        elif f.is_relation is False and f.has_default():
            extra[n] = {"required": False}
    meta = type("Meta", (), {"model": r.model, "fields": [*writable, *read], "read_only_fields": read, "extra_kwargs": extra})
    return type(f"{''.join(p.capitalize() for p in key.replace('.', '-').split('-'))}Data", (Relaxed,), {"Meta": meta, "__doc__": r.help or r.label_plural})
