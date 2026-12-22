from django.apps import AppConfig


class Config(AppConfig):
    name = "core"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from .audit import connect

        connect()
        from importlib import import_module
        from importlib.util import find_spec

        for mod in ("resources_core", "flows"):
            if find_spec(f"core.{mod}"):
                import_module(f"core.{mod}")
