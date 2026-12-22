from core.errors import Problem
from core.resources import simple

from . import models as m
from . import service

ADMIN = {"sysadmin": "all:vcud"}


def _key(self, obj, user, created):
    from core.net import check_url

    if obj.provider == "compatible":
        from django.conf import settings

        if not obj.base_url:
            raise Problem("Enter the address of the endpoint.", "base_url")
        check_url(obj.base_url, settings.AI_ALLOW_PRIVATE_ENDPOINTS)
    else:
        obj.base_url = ""
    if not created:
        old = m.AiKey.objects.get(pk=obj.pk)
        if (old.provider, old.base_url) != (obj.provider, obj.base_url):
            raise Problem("A saved key cannot be pointed at another provider or address. Add a new key instead.", "provider")


def _feature(self, obj, user, created):
    if obj.key and obj.key.user_id:
        raise Problem("Choose a company key, not somebody's own key.", "key")
    if obj.key and not obj.model:
        raise Problem("Choose a model. Press “Test key” to see the models this key can use.", "model")
    if obj.feature == "embedding" and obj.key and obj.key.provider == "anthropic":
        raise Problem("This provider does not offer policy search models. Choose another key, or leave this empty to use the built-in search.", "key")


# Only company keys are listed here. A person's own key is handled by their account page and is never listed to administrators.
simple("ai-keys", m.AiKey, "ai", ADMIN, label="AI key", exclude=("secret", "user"), readonly=("last_tested", "last_result"), list_fields=("name", "provider", "active", "last_tested", "last_result"), nav=False, clean=_key, prepare=lambda self, qs: qs.filter(user__isnull=True), creatable=False)
simple("ai-features", m.AiFeature, "ai", {"sysadmin": "all:vu", "hr_head": "all:v"}, label="AI feature", nav=False, readonly=("feature",), creatable=False, deletable=False, clean=_feature)
simple("ai-usage", m.AiUsage, "ai", {"sysadmin": "all:vx", "hr_head": "all:v"}, label="AI use", label_plural="AI use", creatable=False, editable=False, deletable=False, filters=("feature", "provider", "ok", "at"), date_field="at", list_fields=("at", "feature", "provider", "model", "tokens_in", "tokens_out", "ok", "error"), nav=False)

__all__ = ["service"]
