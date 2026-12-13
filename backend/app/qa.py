"""Answer questions from the compiled wiki, falling back to raw source chunks for detail."""
from .db import connect, log
from .embeddings import embed_one
from .llm import cached_system, check_stop, client, common_params
from .search import search_chunks, search_pages

QA_INSTRUCTIONS = """## Answering questions
You are now answering an engineer's question using the wiki pages and raw source excerpts given
in the user message. Rules:
- Answer only from the provided material. If it is not enough, say what is missing.
- Prefer wiki pages; use raw excerpts for exact details (error messages, commands, dates).
- Cite inline: wiki pages as [[slug]], raw sources as (src: <source> <id>).
- Be concise and practical: lead with the answer, then steps or details.
- Answer in the language of the question."""


def ask(question: str) -> dict:
    e = embed_one(question)
    with connect() as conn:
        pages = search_pages(question, k=6, conn=conn, embedding=e)
        chunks = search_chunks(question, k=8, conn=conn, embedding=e)

        page_ctx = "\n\n".join(
            f'<page slug="{p["slug"]}" title="{p["title"]}">\n{p["content"]}\n</page>' for p in pages
        ) or "(no matching wiki pages)"
        chunk_ctx = "\n\n".join(
            f'<excerpt source="{c["source"]}" id="{c["external_id"]}" title="{c["title"]}">\n{c["content"]}\n</excerpt>'
            for c in chunks
        ) or "(no matching raw excerpts)"

        with client().beta.messages.stream(
            **common_params(),
            max_tokens=16000,
            system=cached_system(QA_INSTRUCTIONS),
            messages=[{"role": "user", "content": (
                f"<wiki_pages>\n{page_ctx}\n</wiki_pages>\n\n<raw_excerpts>\n{chunk_ctx}\n</raw_excerpts>\n\n"
                f"Question: {question}"
            )}],
        ) as stream:
            message = stream.get_final_message()
        check_stop(message)
        answer = "".join(b.text for b in message.content if b.type == "text")
        log(conn, "query", question[:200], {"pages": [p["slug"] for p in pages]})

    seen, sources = set(), []
    for c in chunks:
        if c["document_id"] not in seen:
            seen.add(c["document_id"])
            sources.append({k: c[k] for k in ("document_id", "source", "external_id", "title", "url")})
    return {
        "answer": answer,
        "pages": [{"slug": p["slug"], "title": p["title"], "page_type": p["page_type"]} for p in pages],
        "sources": sources,
    }
