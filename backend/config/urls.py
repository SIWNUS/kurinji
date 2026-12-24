from django.http import JsonResponse
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView

from ai import views as ai
from analytics import checks, dashboards, homes
from core import api
from core import views_auth as a
from core import views_platform as p
from engagement import views as e
from payroll import settings_view as ps
from payroll import views as pay
from talent import careers
from workforce import views as w


def missing(request, *args, **kwargs):
    return JsonResponse({"detail": "There is nothing at this address."}, status=404)


auth = [
    path("state/", a.State.as_view()), path("first/", a.First.as_view()), path("login/", a.Login.as_view()), path("mfa/", a.Mfa.as_view()), path("logout/", a.Logout.as_view()), path("password/", a.Password.as_view()), path("forgot/", a.Forgot.as_view()), path("reset/", a.Reset.as_view()),
    path("candidate-link/", a.CandidateLink.as_view()), path("candidate-link/again/", a.CandidateLinkAgain.as_view()), path("mfa/setup/", a.MfaSetup.as_view()), path("mfa/change/", a.MfaChange.as_view()), path("sessions/", a.Sessions.as_view()), path("sessions/<int:pk>/", a.SessionEnd.as_view()),
    path("oidc/start/", a.OidcStart.as_view()), path("oidc/callback/", a.OidcCallback.as_view()), path("demo/", a.Demo.as_view()), path("practice/", a.Practice.as_view()), path("practice/reset/", a.PracticeReset.as_view()),
]
views = [
    path("health/", p.Health.as_view()), path("me/", p.Me.as_view()), path("me/counts/", p.Counts.as_view()), path("me/data/", p.MyData.as_view()), path("home/<slug:role>/", homes.Home.as_view()),
    path("approvals/", p.Approvals.as_view()), path("approvals/bulk/", p.DecideMany.as_view()), path("approvals/<int:pk>/", p.Decide.as_view()), path("notifications/", p.Notifications.as_view()), path("push/", p.Push.as_view()),
    path("search/", p.Search.as_view()), path("directory/", p.Directory.as_view()), path("org-chart/", p.OrgChart.as_view()), path("person/<int:pk>/", e.Person.as_view()), path("permissions/", p.Permissions.as_view()), path("config/", p.Config.as_view()),
    path("reports/", p.ReportCatalogue.as_view()), path("reports/preview/", p.ReportPreview.as_view()), path("reports/<int:pk>/", p.ReportRun.as_view()),
    path("imports/kinds/", p.ImportKinds.as_view()), path("imports/template/<slug:kind>/", p.ImportTemplate.as_view()), path("imports/", p.Imports.as_view()), path("imports/<int:pk>/", p.ImportOne.as_view()), path("imports/<int:pk>/errors/", p.ImportErrors.as_view()),
    path("letters/<int:pk>/pdf/", p.LetterPdf.as_view()), path("letter-import/", p.LetterImport.as_view()), path("letter-templates/<int:pk>/", p.TemplateEdit.as_view()), path("forms/owed/", p.FormsOwed.as_view()), path("form-submissions/<int:pk>/pdf/", p.FormPdf.as_view()), path("guide/", p.GuideView.as_view()), path("help/", p.HelpSearch.as_view()), path("setup-tasks/", p.Setup.as_view()), path("data-requests/<int:pk>/copy/", p.DataCopy.as_view()),
    path("files/", api.UploadView.as_view()), path("files/<int:pk>/", api.FileView.as_view()),
    path("my/punch/", w.PunchView.as_view()), path("attendance/month/", w.MonthView.as_view()), path("leave/summary/", w.LeaveSummary.as_view()), path("leave/preview/", w.LeavePreview.as_view()), path("leave/calendar/", w.TeamCalendar.as_view()), path("roster/grid/", w.RosterGrid.as_view()),
    path("cameras/<int:pk>/live/", w.CameraLive.as_view()), path("kiosk-setup/", w.KioskActivate.as_view()), path("kiosk/state/", w.KioskState.as_view()), path("kiosk/enrol/", w.KioskEnrol.as_view()), path("kiosk/punch/", w.KioskPunch.as_view()), path("kiosk/sign-out/", w.KioskSignOut.as_view()), path("webhooks/<int:pk>/", w.Webhook.as_view()),
    path("my/pay/", pay.MyPay.as_view()), path("payslips/<int:pk>/", pay.PayslipView.as_view()), path("payslips/<int:pk>/pdf/", pay.PayslipPdf.as_view()), path("tax-certificate/", pay.TaxCertificate.as_view()), path("salary-breakup/", pay.Breakup.as_view()), path("payment-settings/", ps.PaymentSettings.as_view()), path("payment-settings/try/", ps.PaymentTrial.as_view()), path("payment-settings/own-structure/", ps.OwnStructure.as_view()),
    path("registers/", pay.Registers.as_view()),
    path("payroll/<int:pk>/", pay.RunOverview.as_view()), path("payroll/<int:pk>/variance/", pay.Variance.as_view()), path("payroll/<int:pk>/bank-file/", pay.BankFile.as_view()), path("payroll/<int:pk>/reconcile/", pay.Reconcile.as_view()), path("settlements/<int:pk>/", pay.SettlementView.as_view()),
    path("surveys/<int:pk>/", e.SurveyView.as_view()), path("learn/<int:pk>/", e.Learn.as_view()), path("learn/<int:pk>/certificate/", e.Certificate.as_view()),
    path("jobs/<int:pk>/boards/", e.Boards.as_view()), path("interviews/<int:pk>/reply/", e.InterviewReply.as_view()), path("exam/<int:pk>/", e.ExamView.as_view()), path("joining/", e.Joining.as_view()), path("offers/<int:pk>/missing/", e.Missing.as_view()), path("applications/<int:pk>/rounds/", e.Rounds.as_view()), path("skill-matrix/", e.SkillMatrix.as_view()), path("pipeline/", e.Pipeline.as_view()), path("compare/", e.Compare.as_view()),
    path("job-board/", e.JobBoard.as_view()), path("tickets/<int:pk>/", e.HelpdeskThread.as_view()),
    path("dashboards/", dashboards.Dashboards.as_view()), path("dashboards/<slug:key>/", dashboards.DashboardView.as_view()), path("kpis/", dashboards.KpiList.as_view()), path("checks/", checks.Checks.as_view()), path("forecast/", checks.Forecast.as_view()),
    path("ai/settings/", ai.Settings.as_view()), path("ai/keys/", ai.Keys.as_view()), path("ai/keys/<int:pk>/", ai.KeyOne.as_view()), path("ai/chat/", ai.Chat.as_view()), path("ai/chat/<int:pk>/", ai.ChatOne.as_view()), path("ai/summary/", ai.Summarise.as_view()), path("ai/monthly/", ai.Monthly.as_view()),
    path("ai/draft-job/", ai.DraftJob.as_view()), path("ai/draft-exam/", ai.DraftExam.as_view()), path("ai/resume/", ai.ParseResume.as_view()), path("ai/match/", ai.Match.as_view()), path("ai/report/", ai.PlainReport.as_view()), path("ai/ocr/", ai.Ocr.as_view()), path("ai/ocr/<int:pk>/", ai.OcrSave.as_view()),
    path("schema/", SpectacularAPIView.as_view(), name="schema"), path("docs/", SpectacularRedocView.as_view(url_name="schema")),
]
urlpatterns = [
    path("api/auth/", include(auth)), path("api/", include([*views, *api.urls()])), path("api/<path:rest>", missing),
    path("careers", careers.jobs_page), path("careers/", careers.jobs_page), path("careers/sitemap.xml", careers.sitemap), path("careers/jobs.xml", careers.feed), path("careers/status", careers.status_page), path("careers/applied", careers.applied_page), path("careers/<slug:slug>", careers.job_page),
]
