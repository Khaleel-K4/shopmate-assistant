"""Offline comparison of E5 and reciprocal rank fusion with BM25."""

import json
import math
import re
from collections import Counter
from pathlib import Path
from statistics import median
from time import perf_counter

import numpy as np

from shopmate.rag.chunking import chunk_markdown
from shopmate.rag.embeddings import load_embeddings
from shopmate.rag.ingest import DEFAULT_POLICIES_DIR
from shopmate.rag.retriever import DEFAULT_TOP_K
from shopmate.tools.customer_tools import MIN_POLICY_SCORE

HERE = Path(__file__).resolve().parent
STOP = set(
    [
        "a",
        "an",
        "the",
        "i",
        "my",
        "you",
        "me",
        "if",
        "is",
        "do",
        "can",
        "will",
        "to",
        "for",
        "from",
        "on",
        "of",
        "it",
        "in",
        "by",
        "with",
        "and",
        "or",
        "at",
        "be",
    ]
)


def terms(text):
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOP]


def bm25_index(documents):
    """Precompute BM25 term contributions (k1=1.2, b=0.75)."""
    docs = [Counter(terms(doc)) for doc in documents]
    avg = sum(d.total() for d in docs) / len(docs)
    df = Counter(term for d in docs for term in d)
    index = {}
    for term, n in df.items():
        idf = math.log1p((len(docs) - n + 0.5) / (n + 0.5))
        index[term] = np.array(
            [idf * d[term] * 2.2 / (d[term] + 1.2 * (0.25 + 0.75 * d.total() / avg)) for d in docs]
        )
    return index


def fuse(dense_order, index, query):
    """Equal-weight RRF. No lexical credit for zero matches or arbitrary tie breaks."""
    lexical = np.zeros(len(dense_order))
    for term in dict.fromkeys(terms(query)):
        if term in index:
            lexical += index[term]
    scores = {doc: 1 / (60 + r) for r, doc in enumerate(dense_order, 1)}
    for doc in np.flatnonzero(lexical):
        rank = 1 + np.count_nonzero(lexical > lexical[doc])
        scores[doc] += 1 / (60 + rank)
    return sorted(dense_order, key=scores.get, reverse=True)


def read_rows(name):
    return [
        json.loads(s) for s in (HERE / name).read_text(encoding="utf8").splitlines() if s.strip()
    ]


def cases():
    golden = {c["id"]: c for c in read_rows("golden_set.jsonl") if c["expected_sources"]}
    rows = read_rows("hybrid_cases.jsonl")
    if Counter(c["id"] for c in rows) != Counter(golden.keys()):
        raise ValueError("Expected exactly one fixture per policy case")
    for row in rows:
        c = golden[row["id"]]
        if c["language"] == "en" and row["query"] != c["question"]:
            raise ValueError(c["id"])
        yield c["id"], c["language"], row["query"], c["expected_sources"], row["headings"]
    for i, c in enumerate(read_rows("section_questions.jsonl"), 1):
        yield f"extra-{i:02}", "extra", c["en"], [c["file"]], [c["heading"]]


def main():
    chunks = [
        c
        for p in sorted(DEFAULT_POLICIES_DIR.glob("*.md"))
        for c in chunk_markdown(p.name, p.read_text(encoding="utf8"))
    ]
    texts = [c.content for c in chunks]
    index = bm25_index(texts)
    model = load_embeddings("intfloat/multilingual-e5-small")
    vectors = np.asarray(model.embed_documents(texts))
    k = DEFAULT_TOP_K
    results, details, overhead = [], [], []
    for key, group, query, files, headings in cases():
        targets = {
            i for i, c in enumerate(chunks) if c.source_file in files and c.heading in headings
        }
        if {chunks[i].heading for i in targets} != set(headings):
            raise ValueError(f"Missing section for {key}")
        scores = vectors @ model.embed_query(query)
        dense = list(np.argsort(-scores, kind="stable"))
        hybrid = fuse(dense, index, query)
        start = perf_counter()
        for _ in range(50):
            fuse(dense, index, query)
        overhead.append((perf_counter() - start) * 1000 / 50)
        candidates = set(dense[:k])
        reranked = [i for i in hybrid if i in candidates] + dense[k:]
        orders = dense, hybrid, reranked
        ranks = [next(r for r, i in enumerate(order, 1) if i in targets) for order in orders]
        kept = [
            any(i in targets and scores[i] >= MIN_POLICY_SCORE for i in order[:k])
            for order in orders
        ]
        results.append((group, ranks, kept))
        details.append(
            f"| {key} | {query} | {' / '.join(headings)} | {ranks[0]} | {ranks[1]} | "
            f"{ranks[2]} | {chunks[dense[0]].heading} | {chunks[hybrid[0]].heading} |"
        )

    lines = [
        "# Does keyword search improve policy retrieval?",
        "",
        f"All methods rank the same {len(chunks)} policy sections. A hit "
        "requires the expected file and heading. "
        "Either supporting section counts for the OTP and installment refund questions.",
        "",
        f"| Set | Method | First | Top {k} | Top {k} after E5 ≥ {MIN_POLICY_SCORE} | MRR |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for group, label in [
        ("all", "Primary"),
        ("en", "English"),
        ("ar", "Arabic translated"),
        ("extra", "Additional English"),
    ]:
        subset = [(r, s) for g, r, s in results if g == group or (group == "all" and g != "extra")]
        n = len(subset)
        for j, name in enumerate(["E5", "Hybrid", "Rerank"]):
            ranks = [r[j] for r, _ in subset]
            lines.append(
                f"| {label} | {name} | {ranks.count(1)}/{n} | {sum(r <= k for r in ranks)}/{n} | "
                f"{sum(s[j] for _, s in subset)}/{n} | {sum(1 / r for r in ranks) / n:.3f} |"
            )
            if j:
                wins = sum(r[0] > 1 and r[j] == 1 for r, _ in subset)
                losses = sum(r[0] == 1 and r[j] > 1 for r, _ in subset)
                print(label, name, "new firsts", wins, "lost firsts", losses)
    lines += [
        "",
        "MRR averages 1/rank. Higher is better. The last hit column applies "
        "the existing cosine cutoff after ranking.",
        f"Median additional BM25 and fusion time was {median(overhead):.3f} ms/query "
        "(50 repetitions per query, prebuilt index, excluding shared embedding and dense search).",
        "",
        "## Method",
        "",
        "The primary set uses the policy cases from golden_set.jsonl with "
        "frozen English translations "
        "from retrieval_eval.md for Arabic. The additional check uses "
        "the English side of section_questions.jsonl. "
        "These small sets can overlap in topic. They measure retrieval of one supporting section, "
        "not answer accuracy, refusal quality or live translation.",
        "",
        "E5 uses normalized multilingual-e5-small vectors and exact cosine search. Hybrid combines "
        "E5 with BM25 (k1=1.2, b=0.75) by equal-weight reciprocal rank fusion (constant 60). "
        "Only keyword matches get lexical credit. No network, agent or "
        "database calls are required with cached weights.",
        "",
        f"Rerank uses hybrid order only within the first {k} E5 results. This exploratory "
        "variant was added after observing hybrid misses. By design it preserves the E5 "
        "candidate set and cannot recover a section outside it.",
        "",
        "## Section ranks by query",
        "",
        "| Case | Search text | Target | E5 | Hybrid | Rerank | E5 first | Hybrid first |",
        "|---|---|---|---:|---:|---:|---|---|",
    ]
    print("\n".join(lines[:16]))
    (HERE / "reports" / "hybrid_retrieval.md").write_text(
        "\n".join(lines + details) + "\n", encoding="utf8"
    )


if __name__ == "__main__":
    main()
