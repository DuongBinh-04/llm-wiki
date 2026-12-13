export type PageType = "system" | "service" | "incident" | "runbook" | "concept" | "team" | "tool";

export interface PageSummary {
  slug: string;
  title: string;
  page_type: PageType;
  summary: string;
  updated_at?: string;
}

export interface SourceRef {
  id?: number;
  document_id?: number;
  source: string;
  external_id: string;
  title: string;
  url: string | null;
}

export interface Page extends PageSummary {
  content: string;
  created_at: string;
  sources: SourceRef[];
  backlinks: { slug: string; title: string }[];
  revisions: { id: number; reason: string; created_at: string }[];
  existing_slugs: string[];
}

export interface AskResult {
  answer: string;
  pages: PageSummary[];
  sources: SourceRef[];
}

export interface SearchResult {
  pages: PageSummary[];
  chunks: (SourceRef & { content: string })[];
}

export interface Doc extends SourceRef {
  content: string;
  metadata: Record<string, unknown>;
  ingested_at: string;
  compiled_at: string | null;
  compile_error: string | null;
}

export interface Stats {
  documents: { source: string; total: number; compiled: number; failed: number }[];
  pages: { page_type: string; n: number }[];
  sync: { source: string; cursor: string | null; updated_at: string }[];
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...init });
  if (!r.ok) throw new Error(`${r.status} ${(await r.text()).slice(0, 300)}`);
  return r.json();
}

export const api = {
  stats: () => req<Stats>("/api/stats"),
  pages: (q?: string) => req<PageSummary[]>(`/api/pages${q ? `?q=${encodeURIComponent(q)}` : ""}`),
  page: (slug: string) => req<Page>(`/api/pages/${encodeURIComponent(slug)}`),
  doc: (id: number) => req<Doc>(`/api/documents/${id}`),
  search: (q: string) => req<SearchResult>(`/api/search?q=${encodeURIComponent(q)}`),
  ask: (question: string) => req<AskResult>("/api/ask", { method: "POST", body: JSON.stringify({ question }) }),
  log: () => req<{ at: string; kind: string; title: string }[]>("/api/log"),
};
