export type Toast = { id: number; text: string; tone: "good" | "bad" };
let list: Toast[] = [], n = 0;
const listeners = new Set<() => void>();
const tell = () => listeners.forEach((f) => f());

export function toast(text: string, tone: Toast["tone"] = "good") {
  const id = ++n;
  list = [...list.slice(-2), { id, text, tone }];
  tell();
  setTimeout(() => dismiss(id), tone === "bad" ? 9000 : 4500);
}
export function dismiss(id: number) { list = list.filter((t) => t.id !== id); tell(); }
export const toasts = { get: () => list, listen: (f: () => void) => { listeners.add(f); return () => { listeners.delete(f); }; } };
