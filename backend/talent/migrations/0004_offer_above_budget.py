"""Installations made earlier get the extra step for offers above the budget. New ones get it from the starting data."""
from django.db import migrations

WHEN = [{"field": "over_budget", "op": "gt", "value": 0}]


def add(apps, schema_editor):
    using = schema_editor.connection.alias
    Definition, Step, Role = (apps.get_model("core", n) for n in ("WorkflowDefinition", "WorkflowStep", "Role"))
    role = Role.objects.using(using).filter(key="management").first()
    for d in Definition.objects.using(using).filter(key="offer") if role else []:
        steps = list(Step.objects.using(using).filter(definition=d).order_by("order"))
        if any("over_budget" in str(s.conditions) for s in steps):
            continue
        Step.objects.using(using).create(definition=d, order=max((s.order for s in steps), default=0) + 1, name="Management, above the budget", approver_type="role", role=role, sla_hours=48, conditions=WHEN,
                                         escalate_to=Role.objects.using(using).filter(key="hr_head").first())


class Migration(migrations.Migration):
    dependencies = [("talent", "0003_screening"), ("core", "0004_alter_workflowinstance_summary")]
    operations = [migrations.RunPython(add, migrations.RunPython.noop)]
