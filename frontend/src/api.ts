import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { toast } from "./toast";

/** Records are shaped by the server's own metadata, so they are read by field name. */
export type Row = Record<string, any>;

export class ApiError extends Error {
  constructor(message: string, readonly status: number, readonly fields: Record<string, string[]> = {}, readonly code = "") {
    super(message);
  }
}

export const cookie = (name: string) => document.cookie.split("; ").find((c) => c.startsWith(`${name}=`))?.slice(name.length + 1) ?? "";

export async function api<T = any>(path: string, body?: unknown, method = body === undefined ? "GET" : "POST"): Promise<T> {
  const form = body instanceof FormData;
  let r: Response;
  try {
    r = await fetch(`/api/${path}`, {
      method, credentials: "same-origin", body: body === undefined ? undefined : form ? body : JSON.stringify(body),
      headers: { Accept: "application/json", ...(form || body === undefined ? {} : { "Content-Type": "application/json" }), ...(method === "GET" ? {} : { "X-CSRFToken": cookie("csrftoken") }) },
    });
  } catch {
    throw new ApiError("There is no connection. Check your network and try again.", 0);
  }
  if (r.status === 204) return undefined as T;
  const data = r.headers.get("Content-Type")?.includes("json") ? await r.json() : null;
  if (!r.ok) {
    if (data?.code === "practice_ended") location.reload();
    if (r.status === 401 && !path.startsWith("auth/")) window.dispatchEvent(new Event("signed-out"));
    throw new ApiError(data?.detail ?? "The server could not do this. Try again in a minute.", r.status, data?.fields ?? {}, data?.code ?? "");
  }
  return data as T;
}

/** Saves a file made by the server. */
export async function download(path: string, body?: unknown) {
  const r = await fetch(`/api/${path}`, body === undefined ? { credentials: "same-origin" } : { method: "POST", credentials: "same-origin", body: JSON.stringify(body), headers: { "Content-Type": "application/json", "X-CSRFToken": cookie("csrftoken") } });
  if (!r.ok) {
    const d = await r.json().catch(() => null);
    throw new ApiError(d?.detail ?? "The file could not be made.", r.status);
  }
  const name = /filename="?([^";]+)/.exec(r.headers.get("Content-Disposition") ?? "")?.[1] ?? "download";
  const a = document.createElement("a");
  a.href = URL.createObjectURL(await r.blob());
  a.download = decodeURIComponent(name);
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10_000);
}

export function useGet<T = any>(path: string | null, options: { keep?: boolean; every?: number } = {}) {
  return useQuery<T, ApiError>({
    queryKey: [path], enabled: path !== null, queryFn: () => api<T>(path!), refetchInterval: options.every,
    // While filters or pages change, the last answer stays. An answer to a different question never does.
    placeholderData: options.keep ? (old: any, was: any) => String(was?.queryKey.at(-1)).split("?")[0] === path?.split("?")[0] ? old : undefined : undefined,
  });
}

/** Runs a change, says what happened, and refreshes what is on screen. Returns undefined if it failed. */
export function useRun() {
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const run = useCallback(async <T = any>(work: () => Promise<T>, options: { ok?: string | null; quiet?: boolean; onError?: (e: ApiError) => void } = {}): Promise<T | undefined> => {
    setBusy(true);
    try {
      const r = await work();
      const said = options.ok === undefined ? (r as any)?.detail : options.ok;
      if (said && typeof said === "string") toast(said);
      if (!options.quiet) await qc.invalidateQueries();
      return r;
    } catch (e) {
      const err = e instanceof ApiError ? e : new ApiError(e instanceof Error ? e.message : "This did not work.", 0);
      if (options.onError) options.onError(err);
      else toast(err.message, "bad");
      return undefined;
    } finally {
      setBusy(false);
    }
  }, [qc]);
  return { run, busy };
}
