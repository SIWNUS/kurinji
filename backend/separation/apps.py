from django.apps import AppConfig


class Config(AppConfig):
    name = "separation"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from importlib import import_module
        from importlib.util import find_spec

        for mod in ("resources", "flows"):
            if find_spec(f"separation.{mod}"):
                import_module(f"separation.{mod}")
