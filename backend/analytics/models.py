from django.db import models


class KpiSnapshot(models.Model):
    """One KPI for one month, so trends survive later corrections."""

    AUDIT = False
    kpi = models.CharField(max_length=60, db_index=True)
    month = models.DateField()
    company = models.ForeignKey("org.Company", models.CASCADE, null=True)
    value = models.DecimalField(max_digits=16, decimal_places=2, null=True)

    class Meta:
        unique_together = [("kpi", "month", "company")]
