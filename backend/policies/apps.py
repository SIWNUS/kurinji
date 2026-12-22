from django.apps import AppConfig


class Config(AppConfig):
    name = "policies"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from importlib import import_module
        from importlib.util import find_spec

        for mod in ("resources", "flows"):
            if find_spec(f"policies.{mod}"):
                import_module(f"policies.{mod}")
