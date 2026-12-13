import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { api, type AskResult, type Doc, type Page, type PageSummary, type SearchResult, type Stats } from "./api";

// ---------- tiny hash router: #/ask, #/wiki, #/wiki/<slug>, #/search/<q>, #/doc/<id>, #/status
function useRoute(): string[] {
  const read = () => (window.location.hash.replace(/^#\/?/, "") || "ask").split("/").map(decodeURIComponent);
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const on = () => setRoute(read());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return route;
}

function useLoad<T>(fn: () => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    setData(null);
    setError(null);
    fn().then((d) => alive && setData(d)).catch((e) => alive && setError(String(e)));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return { data, error };
}

// [[slug]] -> markdown link; links to pages that don't exist yet get a "missing" marker
function WikiMarkdown({ text, existing }: { text: string; existing?: Set<string> }) {
  const md = text.replace(/\[\[([a-z0-9][a-z0-9-]*)\]\]/g, (_, slug: string) =>
    existing && !existing.has(slug) ? `[${slug}](#/missing/${slug})` : `[${slug}](#/wiki/${slug})`,
  );
  return (
    <div className="markdown">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ href, children }) =>
            href?.startsWith("#/missing/") ? (
              <span className="missing" title="Page not written yet">{children}</span>
            ) : (
              <a href={href} target={href?.startsWith("#") ? undefined : "_blank"} rel="noreferrer">
                {children}
              </a>
            ),
        }}
      >
        {md}
      </ReactMarkdown>
    </div>
  );
}

const Badge = ({ children }: { children: ReactNode }) => <span className="badge">{children}</span>;
const Err = ({ msg }: { msg: string | null }) => (msg ? <p className="error">{msg}</p> : null);
const Loading = () => <p className="muted">Loading…</p>;

function SourceList({ sources }: { sources: { id?: number; document_id?: number; source: string; external_id: string; title: string; url: string | null }[] }) {
  return (
    <ul className="sources">
      {sources.map((s) => (
        <li key={`${s.source}:${s.external_id}`}>
          <Badge>{s.source}</Badge> <a href={`#/doc/${s.id ?? s.document_id}`}>{s.title}</a>
          {s.url && (
            <a className="ext" href={s.url} target="_blank" rel="noreferrer">
              open ↗
            </a>
          )}
        </li>
      ))}
    </ul>
  );
}

// ---------- views
function AskView() {
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [history, setHistory] = useState<{ q: string; r?: AskResult; err?: string }[]>([]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    const question = q.trim();
    if (!question || busy) return;
    setBusy(true);
    setQ("");
    setHistory((h) => [{ q: question }, ...h]);
    try {
      const r = await api.ask(question);
      setHistory((h) => [{ q: question, r }, ...h.slice(1)]);
    } catch (err) {
      setHistory((h) => [{ q: question, err: String(err) }, ...h.slice(1)]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <form onSubmit={submit} className="ask">
        <textarea
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && !e.shiftKey && submit(e)}
          placeholder="Ask about systems, incidents, runbooks… (Enter to send, Shift+Enter for newline)"
          rows={3}
        />
        <button disabled={busy}>{busy ? "Thinking…" : "Ask"}</button>
      </form>
      {history.map((h, i) => (
        <div key={history.length - i} className="card">
          <p className="question">{h.q}</p>
          {!h.r && !h.err && <Loading />}
          <Err msg={h.err ?? null} />
          {h.r && (
            <>
              <WikiMarkdown text={h.r.answer} />
              {h.r.pages.length > 0 && (
                <p className="muted">
                  Wiki pages used:{" "}
                  {h.r.pages.map((p) => (
                    <a key={p.slug} href={`#/wiki/${p.slug}`} className="chip">
                      {p.title}
                    </a>
                  ))}
                </p>
              )}
              {h.r.sources.length > 0 && (
                <details>
                  <summary className="muted">Raw sources ({h.r.sources.length})</summary>
                  <SourceList sources={h.r.sources} />
                </details>
              )}
            </>
          )}
        </div>
      ))}
    </div>
  );
}

function WikiList() {
  const [filter, setFilter] = useState("");
  const { data, error } = useLoad(() => api.pages(), []);
  const groups = new Map<string, PageSummary[]>();
  for (const p of data ?? []) {
    if (filter && !`${p.title} ${p.summary}`.toLowerCase().includes(filter.toLowerCase())) continue;
    groups.set(p.page_type, [...(groups.get(p.page_type) ?? []), p]);
  }
  return (
    <div>
      <input className="filter" placeholder="Filter pages…" value={filter} onChange={(e) => setFilter(e.target.value)} />
      <Err msg={error} />
      {!data && !error && <Loading />}
      {data && data.length === 0 && <p className="muted">The wiki is empty. Run sync + compile first.</p>}
      {[...groups.entries()].sort().map(([type, pages]) => (
        <section key={type}>
          <h3>
            {type} <span className="muted">({pages.length})</span>
          </h3>
          <ul className="pagelist">
            {pages.map((p) => (
              <li key={p.slug}>
                <a href={`#/wiki/${p.slug}`}>{p.title}</a> <span className="muted">— {p.summary}</span>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

function PageView({ slug }: { slug: string }) {
  const { data: page, error } = useLoad<Page>(() => api.page(slug), [slug]);
  if (error) return <Err msg={error} />;
  if (!page) return <Loading />;
  return (
    <div className="page">
      <article>
        <p className="muted">
          <Badge>{page.page_type}</Badge> updated {new Date(page.updated_at!).toLocaleString()}
        </p>
        <h1>{page.title}</h1>
        <WikiMarkdown text={page.content} existing={new Set(page.existing_slugs)} />
      </article>
      <aside>
        <h4>Sources ({page.sources.length})</h4>
        <SourceList sources={page.sources} />
        <h4>Linked from ({page.backlinks.length})</h4>
        <ul>
          {page.backlinks.map((b) => (
            <li key={b.slug}>
              <a href={`#/wiki/${b.slug}`}>{b.title}</a>
            </li>
          ))}
        </ul>
        <h4>Revisions ({page.revisions.length})</h4>
        <ul className="muted small">
          {page.revisions.map((r) => (
            <li key={r.id}>
              {new Date(r.created_at).toLocaleDateString()} — {r.reason}
            </li>
          ))}
        </ul>
      </aside>
    </div>
  );
}

function SearchView({ q }: { q: string }) {
  const { data, error } = useLoad<SearchResult | null>(() => (q ? api.search(q) : Promise.resolve(null)), [q]);
  if (!q) return <p className="muted">Type in the search box above.</p>;
  if (error) return <Err msg={error} />;
  if (!data) return <Loading />;
  return (
    <div>
      <h3>Wiki pages</h3>
      <ul className="pagelist">
        {data.pages.map((p) => (
          <li key={p.slug}>
            <Badge>{p.page_type}</Badge> <a href={`#/wiki/${p.slug}`}>{p.title}</a>{" "}
            <span className="muted">— {p.summary}</span>
          </li>
        ))}
      </ul>
      <h3>Raw source excerpts</h3>
      {data.chunks.map((c, i) => (
        <div key={i} className="card">
          <p>
            <Badge>{c.source}</Badge> <a href={`#/doc/${c.document_id}`}>{c.title}</a>
          </p>
          <pre className="excerpt">{c.content.slice(0, 600)}</pre>
        </div>
      ))}
    </div>
  );
}

function DocView({ id }: { id: number }) {
  const { data: doc, error } = useLoad<Doc>(() => api.doc(id), [id]);
  if (error) return <Err msg={error} />;
  if (!doc) return <Loading />;
  return (
    <div>
      <p className="muted">
        <Badge>{doc.source}</Badge> {doc.external_id} · ingested {new Date(doc.ingested_at).toLocaleString()} ·{" "}
        {doc.compiled_at ? `compiled ${new Date(doc.compiled_at).toLocaleString()}` : "not compiled yet"}
        {doc.url && (
          <>
            {" "}
            · <a href={doc.url} target="_blank" rel="noreferrer">open original ↗</a>
          </>
        )}
      </p>
      <Err msg={doc.compile_error} />
      <WikiMarkdown text={doc.content} />
    </div>
  );
}

function StatusView() {
  const { data, error } = useLoad<[Stats, { at: string; kind: string; title: string }[]]>(
    () => Promise.all([api.stats(), api.log()]),
    [],
  );
  if (error) return <Err msg={error} />;
  if (!data) return <Loading />;
  const [stats, log] = data;
  return (
    <div>
      <h3>Raw documents</h3>
      <table>
        <thead>
          <tr><th>Source</th><th>Total</th><th>Compiled</th><th>Failed</th><th>Last sync cursor</th></tr>
        </thead>
        <tbody>
          {stats.documents.map((d) => (
            <tr key={d.source}>
              <td>{d.source}</td><td>{d.total}</td><td>{d.compiled}</td><td>{d.failed}</td>
              <td>{stats.sync.find((s) => s.source === d.source)?.cursor ?? "-"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <h3>Wiki pages</h3>
      <p>{stats.pages.map((p) => `${p.page_type}: ${p.n}`).join(" · ") || "none"}</p>
      <h3>Recent activity</h3>
      <ul className="small">
        {log.map((l, i) => (
          <li key={i}>
            <span className="muted">{new Date(l.at).toLocaleString()}</span> <Badge>{l.kind}</Badge> {l.title}
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function App() {
  const [view, ...rest] = useRoute();
  const [q, setQ] = useState("");
  const nav = [
    ["ask", "Ask"],
    ["wiki", "Wiki"],
    ["status", "Status"],
  ];
  let body: ReactNode;
  if (view === "wiki" && rest[0]) body = <PageView slug={rest[0]} />;
  else if (view === "wiki") body = <WikiList />;
  else if (view === "search") body = <SearchView q={rest.join("/")} />;
  else if (view === "doc") body = <DocView id={Number(rest[0])} />;
  else if (view === "status") body = <StatusView />;
  else body = <AskView />;

  return (
    <>
      <header>
        <a href="#/ask" className="brand">LLM Wiki</a>
        <nav>
          {nav.map(([k, label]) => (
            <a key={k} href={`#/${k}`} className={view === k ? "active" : ""}>
              {label}
            </a>
          ))}
        </nav>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (q.trim()) window.location.hash = `#/search/${encodeURIComponent(q.trim())}`;
          }}
        >
          <input placeholder="Search…" value={q} onChange={(e) => setQ(e.target.value)} />
        </form>
      </header>
      <main>{body}</main>
    </>
  );
}
