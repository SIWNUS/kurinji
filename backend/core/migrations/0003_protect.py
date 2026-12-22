"""The database itself refuses to change the audit log, or a payslip whose run is locked."""
from django.db import migrations

UP = """
CREATE OR REPLACE FUNCTION refuse_change() RETURNS trigger AS $$
BEGIN RAISE EXCEPTION '% entries cannot be changed or deleted', TG_TABLE_NAME USING ERRCODE = 'check_violation'; END $$ LANGUAGE plpgsql;
CREATE TRIGGER audit_append_only BEFORE UPDATE OR DELETE ON core_auditlog FOR EACH ROW EXECUTE FUNCTION refuse_change();

CREATE OR REPLACE FUNCTION payslip_locked() RETURNS trigger AS $$
DECLARE run bigint; state text;
BEGIN
  IF TG_TABLE_NAME = 'payroll_payslip' THEN run := OLD.run_id;
  ELSIF TG_OP = 'INSERT' THEN SELECT p.run_id INTO run FROM payroll_payslip p WHERE p.id = NEW.payslip_id;
  ELSE SELECT p.run_id INTO run FROM payroll_payslip p WHERE p.id = OLD.payslip_id;
  END IF;
  SELECT status INTO state FROM payroll_payrollrun WHERE id = run;
  IF state IN ('locked', 'paid') THEN RAISE EXCEPTION 'This payslip belongs to a locked payroll run and cannot be changed' USING ERRCODE = 'check_violation'; END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;
CREATE TRIGGER payslip_locked BEFORE UPDATE OR DELETE ON payroll_payslip FOR EACH ROW EXECUTE FUNCTION payslip_locked();
CREATE TRIGGER payslipline_locked BEFORE UPDATE OR DELETE ON payroll_payslipline FOR EACH ROW EXECUTE FUNCTION payslip_locked();

CREATE OR REPLACE FUNCTION run_locked() RETURNS trigger AS $$
BEGIN
  IF OLD.status IN ('locked', 'paid') THEN
    IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'A locked payroll run cannot be deleted' USING ERRCODE = 'check_violation'; END IF;
    IF NEW.status NOT IN ('locked', 'paid') OR NEW.start <> OLD.start OR NEW."end" <> OLD."end" OR NEW.totals <> OLD.totals THEN
      RAISE EXCEPTION 'A locked payroll run cannot be reopened or changed' USING ERRCODE = 'check_violation'; END IF;
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;
CREATE TRIGGER run_locked BEFORE UPDATE OR DELETE ON payroll_payrollrun FOR EACH ROW EXECUTE FUNCTION run_locked();
"""
DOWN = """
DROP TRIGGER IF EXISTS audit_append_only ON core_auditlog;
DROP TRIGGER IF EXISTS payslip_locked ON payroll_payslip;
DROP TRIGGER IF EXISTS payslipline_locked ON payroll_payslipline;
DROP TRIGGER IF EXISTS run_locked ON payroll_payrollrun;
DROP FUNCTION IF EXISTS refuse_change(); DROP FUNCTION IF EXISTS payslip_locked(); DROP FUNCTION IF EXISTS run_locked();
"""


class Migration(migrations.Migration):
    dependencies = [("core", "0002_initial"), ("payroll", "0001_initial")]
    operations = [migrations.RunSQL(UP, DOWN)]
