import { api, ApiError, type Row } from "./api";
import { toast } from "./toast";

const KEY = "punches";
/** Punches made without a connection. Each has its own id, so sending one twice records it once. */
export const waiting = (): Row[] => { try { return JSON.parse(localStorage.getItem(KEY) ?? "[]"); } catch { return []; } };
const keep = (l: Row[]) => localStorage.setItem(KEY, JSON.stringify(l));
export const newId = () => typeof crypto.randomUUID === "function" ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`;

let sending = false;
export async function flush() {
  if (sending || !navigator.onLine || !waiting().length) return;
  sending = true;
  try {
    for (const p of waiting()) {
      try { await api("my/punch/", p.body); } catch (e) {
        if (!(e instanceof ApiError) || e.status === 0 || e.status >= 500 || e.status === 401 || e.status === 429) return;
        toast(`A saved punch was refused: ${e.message}`, "bad");
      }
      keep(waiting().filter((x) => x.body.client_id !== p.body.client_id));
    }
    toast("Your saved punches are sent.");
  } finally { sending = false; }
}
/** Sends a punch, or keeps it on this phone until there is a connection. */
export async function punch(body: Row, user: number): Promise<Row | null> {
  const full = { ...body, client_id: newId(), at: new Date().toISOString() };
  try { return await api("my/punch/", full); } catch (e) {
    if (!(e instanceof ApiError) || e.status !== 0) throw e;
    keep([...waiting(), { user, body: full }]);
    window.dispatchEvent(new Event("punch-saved"));
    return null;
  }
}
