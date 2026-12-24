import "@fontsource-variable/anek-latin/wdth.css";
import "@fontsource-variable/anek-tamil/index.css";
import "@fontsource-variable/anek-devanagari/index.css";
import "@fontsource/mukta/400.css"; import "@fontsource/mukta/500.css"; import "@fontsource/mukta/600.css"; import "@fontsource/mukta/700.css";
import "@fontsource/mukta-malar/400.css"; import "@fontsource/mukta-malar/600.css";
import "./styles.css";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Component, type ComponentType, lazy, type ReactNode, StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router";
import { AppProvider, useApp } from "./app";
import { AuthRoutes, NewPassword } from "./auth";
import { Home } from "./homes";
import { isKiosk, Kiosk, KioskSetup } from "./kiosk";
import { DetailPage, ListPage, RecordList } from "./records";
import { Shell } from "./shell";
import { Button, Empty, LinkButton, Loading } from "./ui";

/** Screens load when first opened, so a phone on a slow network gets the first screen quickly. */
const from = <M extends Record<string, any>,>(load: () => Promise<M>) => (name: keyof M) => { const C = lazy<ComponentType>(() => load().then((m) => ({ default: m[name] }))); return <C />; };
const self = from(() => import("./self")), work = from(() => import("./work")), admin = from(() => import("./admin")), hiring = from(() => import("./hiring")), exam = from(() => import("./exam")), letters = from(() => import("./letters")), payment = from(() => import("./payment"));

class Guard extends Component<{ children: ReactNode; at: string }, { bad: boolean; at: string }> {
  state = { bad: false, at: this.props.at };
  static getDerivedStateFromError = () => ({ bad: true });
  static getDerivedStateFromProps = (p: { at: string }, s: { at: string }) => p.at !== s.at ? { bad: false, at: p.at } : null;
  render() { return this.state.bad ? <Empty title="This screen stopped working" action={<Button kind="main" onClick={() => location.reload()}>Load it again</Button>}>Your saved work is safe. If it happens again, tell your administrator what you were doing.</Empty> : this.props.children; }
}
const Page = ({ children }: { children: ReactNode }) => <Guard at={useLocation().pathname}><Suspense fallback={<Loading />}>{children}</Suspense></Guard>;
const pages: [string, ReactNode][] = [
  ["/", <Home />], ["/approvals", self("Approvals")], ["/tasks", self("TasksPage")], ["/policies", self("Policies")], ["/policies/:id", self("PolicyPage")], ["/announcements", self("Announcements")], ["/announcements/:id", self("AnnouncementPage")], ["/surveys", self("Surveys")], ["/surveys/:id", self("SurveyPage")], ["/letter/:id", self("LetterPage")], ["/help", self("HelpPage")], ["/help/:id", self("HelpPage")], ["/my-pay", self("MyPay")], ["/payslip/:id", self("Payslip")], ["/my-attendance", self("Attendance")], ["/attendance/:id", self("Attendance")], ["/leave", self("Leave")], ["/team-calendar", self("TeamCalendar")], ["/tax", self("Tax")], ["/job-board", self("JobBoard")], ["/directory", self("Directory")], ["/org-chart", self("OrgChart")], ["/forms", self("Forms")], ["/learning", self("Learning")], ["/learning/:id", self("Course")], ["/profile", self("ProfileLink")], ["/account", self("Account")],
  ["/people/:id", work("Person")], ["/payroll", work("PayrollRuns")], ["/payroll/:id", work("PayrollRun")], ["/registers", work("Registers")], ["/salary-structures", <RecordList resource="salary-structures" about="How a yearly cost is split into monthly pay. Open one to try it with an amount." />], ["/salary-structures/:id", work("Structure")], ["/r/settlements/:id", work("Settlement")], ["/roster", work("Roster")], ["/skill-matrix", work("SkillMatrix")], ["/pipeline", work("Pipeline")], ["/compare", work("Compare")], ["/r/applications/:id", work("Application")], ["/r/jobs/:id", hiring("JobPage")], ["/r/candidates/:id", work("CandidatePage")], ["/exam/:id", exam("ExamPage")], ["/r/exams/:id", exam("ExamRecord")], ["/r/letter-templates", letters("Templates")], ["/r/letter-templates/:id", letters("Template")], ["/letters/import", letters("ImportLetter")], ["/joining", letters("Joining")], ["/payment-settings", payment("PaymentSettings")], ["/r/offers/:id", letters("Offer")], ["/r/form-submissions/:id", self("FormAnswer")], ["/r/job-descriptions", work("JobDescription")], ["/helpdesk", work("Helpdesk")], ["/helpdesk/:id", work("Ticket")], ["/cases", work("Cases")], ["/cases/:id", work("CasePage")], ["/r/appraisals/:id", work("Appraisal")], ["/r/claims", work("Claims")], ["/r/employee-documents", work("EmployeeDocuments")],
  ["/dashboards", admin("Dashboards")], ["/monitoring", admin("Monitoring")], ["/checks", admin("Checks")], ["/setup", admin("Setup")], ["/import", admin("Import")], ["/reports", admin("Reports")], ["/reports/:id", admin("Report")], ["/workflows", admin("Workflows")], ["/workflows/:id", admin("Workflow")], ["/automation", admin("Automation")], ["/permissions", admin("Permissions")], ["/ai-settings", admin("AISettings")], ["/integrations", admin("Integrations")], ["/cameras", admin("Cameras")], ["/r/cameras", admin("Cameras")], ["/r/kiosk-reviews", admin("KioskReviews")], ["/kiosk", <KioskSetup />],
  ["/r/:key", <ListPage />], ["/r/:key/:id", <DetailPage />],
  ["*", <Empty title="There is no such page" action={<LinkButton to="/" kind="main">Go home</LinkButton>}>The address may be old or mistyped.</Empty>],
];
function Inside() {
  const { me, reload } = useApp();
  if (me.must_change_password) return <NewPassword done={reload} />;
  return <Routes><Route path="/candidate-link" element={<Navigate to="/" replace />} /><Route element={<Shell />}>{pages.map(([path, el]) => <Route key={path} path={path} element={<Page>{el}</Page>} />)}</Route></Routes>;
}
const client = new QueryClient({ defaultOptions: { queries: { retry: (n, e: any) => n < 2 && (e?.status === 0 || e?.status >= 502), staleTime: 15_000, refetchOnWindowFocus: false, networkMode: "always" }, mutations: { networkMode: "always" } } });
createRoot(document.getElementById("root")!).render(<StrictMode>{location.pathname === "/kiosk" && isKiosk() ? <Kiosk /> : <QueryClientProvider client={client}><BrowserRouter><AppProvider gate={(s, again) => <AuthRoutes sso={s.sso} again={again} fresh={s.first} loading={s.loading} demo={s.demo} />}><Inside /></AppProvider></BrowserRouter></QueryClientProvider>}</StrictMode>);
if ("serviceWorker" in navigator && import.meta.env.PROD) void navigator.serviceWorker.register("/sw.js");
