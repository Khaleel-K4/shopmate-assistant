"""Turn text into vectors (embeddings) with a local multilingual E5 model.

An embedding is a list of numbers that captures what a text *means*. Texts with similar
meaning get vectors that point in a similar direction, even across languages: an
Arabic question and the English policy sentence that answers it end up close together.
That's what makes cross-lingual retrieval work while the policy documents stay in
English.

The model runs on our own CPU: free, offline after the first download, no rate limits.

Three E5-specific rules, all handled here so callers can't get them wrong:
1. Prefixes. E5 was trained with "query: " in front of questions and "passage: " in
   front of the texts being searched. Leaving them out measurably hurts retrieval.
2. Normalization. Every vector is scaled to length 1, so cosine similarity is a plain
   dot product. pgvector's cosine distance operator (<=>) then gives the same ranking.
3. Fixed size. multilingual-e5-small returns 384 numbers per text. The pgvector column
   is declared vector(384), so a model with another size is refused at load time.
"""

from functools import lru_cache
from typing import TYPE_CHECKING

from langchain_core.embeddings import Embeddings

from shopmate.config import get_settings

if TYPE_CHECKING:
    # Only for type hints. The real import happens inside load_embeddings(), because
    # importing sentence-transformers loads PyTorch, which takes several seconds; unit
    # tests and code that never embeds anything shouldn't pay for that.
    from sentence_transformers import SentenceTransformer

# Must match the vector(...) column in the pgvector migration (step 1.6).
EMBEDDING_DIMENSIONS = 384

QUERY_PREFIX = "query: "
PASSAGE_PREFIX = "passage: "


class E5Embeddings(Embeddings):
    """LangChain `Embeddings` for E5 models: adds the prefixes and normalizes vectors.

    Implementing LangChain's interface (embed_query / embed_documents) means any
    LangChain component that needs embeddings can use this class directly.
    """

    def __init__(self, model: "SentenceTransformer") -> None:
        self._model = model

    def embed_query(self, text: str) -> list[float]:
        """Embed a user question (what we search *with*)."""
        return self._encode([QUERY_PREFIX + text])[0]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed policy chunks (what we search *in*)."""
        return self._encode([PASSAGE_PREFIX + text for text in texts])

    def _encode(self, texts: list[str]) -> list[list[float]]:
        vectors = self._model.encode(
            texts,
            # We add the prefixes ourselves. An empty prompt stops sentence-transformers
            # from also adding a default prompt from the model's config (no double prefix).
            prompt="",
            normalize_embeddings=True,
            convert_to_numpy=True,
        )
        # numpy array -> plain Python floats, which psycopg and JSON understand.
        return vectors.tolist()


@lru_cache
def get_embeddings() -> E5Embeddings:
    """Return the shared embeddings object, loading the model on first use only.

    Loading takes a few seconds (and downloads ~470 MB the very first time), so the
    whole process shares one loaded model instead of loading it per request.
    """
    return load_embeddings(get_settings().embedding_model)


def load_embeddings(model_name: str) -> E5Embeddings:
    """Load an E5 model from Hugging Face (or the local cache) and check its size."""
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(model_name, device="cpu")
    dimensions = model.get_embedding_dimension()
    if dimensions != EMBEDDING_DIMENSIONS:
        raise ValueError(
            f"{model_name} makes {dimensions}-dimensional vectors, but the database "
            f"column holds {EMBEDDING_DIMENSIONS}. Pick a model with "
            f"{EMBEDDING_DIMENSIONS} dimensions or add a migration that changes the column."
        )
    return E5Embeddings(model)
