from django.apps import AppConfig


class Config(AppConfig):
    name = "analytics"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from importlib import import_module

        for mod in ("dashboards",):

            import_module(f"analytics.{mod}")
