import { useQueryClient } from "@tanstack/react-query";
import { createContext, type ReactNode, useContext, useEffect, useState } from "react";
import { api, type Row, useGet } from "./api";
import { Loading, Problem } from "./ui";

export type MenuItem = { label: string; url: string; icon: string };
export type MenuSection = { section: string; icon: string; groups: { name: string; items: MenuItem[] }[] };
export type RoleInfo = { key: string; name: string; menu: MenuSection[]; quick: MenuItem[] };
export type Me = {
  id: number; name: string; username: string; email: string; language: string; mfa: boolean; must_change_password: boolean; preferences: Row;
  employee: Row | null; candidate: number | null; roles: RoleInfo[]; can: Record<string, string[]>; resources: Record<string, { label: string; plural: string; module: string; nav: boolean }>;
};
type State = { signed_in: boolean; product: string; sso: boolean; push_key: string; practice: boolean; first: boolean; loading: boolean; demo: boolean };
type Ctx = { me: Me; state: State; role: RoleInfo; setRole: (key: string) => void; can: (key: string, action?: string) => boolean; reload: () => void };
const C = createContext<Ctx | null>(null);
export const useApp = () => useContext(C)!;

export function AppProvider({ children, gate }: { children: ReactNode; gate: (s: State, again: () => void) => ReactNode }) {
  const state = useGet<State>("auth/state/"), qc = useQueryClient(), inside = !!state.data?.signed_in;
  const me = useGet<Me>(inside ? "me/" : null);
  const [key, setKey] = useState(() => new URLSearchParams(location.search).get("as") ?? sessionStorage.getItem("role") ?? "");
  useEffect(() => { const out = () => { qc.clear(); void state.refetch(); }; window.addEventListener("signed-out", out); return () => window.removeEventListener("signed-out", out); });
  if (state.error) return <div className="main"><Problem error={state.error} retry={() => state.refetch()} /></div>;
  if (!state.data) return <div className="main"><Loading /></div>;
  if (!inside) return gate(state.data, () => { qc.clear(); void state.refetch(); });
  if (me.error) return <div className="main"><Problem error={me.error} retry={() => me.refetch()} /></div>;
  if (!me.data) return <div className="main"><Loading /></div>;
  const m = me.data, role = m.roles.find((r) => r.key === key) ?? m.roles.find((r) => r.key === m.preferences.role) ?? m.roles[0];
  if (!role) return <div className="main"><div className="empty"><strong>Your account has no role yet</strong><p>Ask your administrator to give you a role, then sign in again.</p></div></div>;
  document.documentElement.lang = m.language;
  return <C.Provider value={{ me: m, state: state.data, role, setRole: (k) => { sessionStorage.setItem("role", k); setKey(k); }, can: (k, a = "view") => !!m.can[k]?.includes(a), reload: () => void qc.invalidateQueries() }}>{children}</C.Provider>;
}

export async function signOut() {
  await api("auth/logout/", {});
  sessionStorage.clear();
  location.href = "/";
}
