"""Tests with the real multilingual E5 model (step 1.5 "done when").

Opt-in: uv run pytest -m model -s   (-s shows the printed similarity scores)
The first run downloads the model (~470 MB); later runs load it from the local cache.

About the numbers: E5 similarities sit in a narrow band. Even unrelated sentences
usually score ~0.8, and a perfect translation ~0.9. So the tests check *ranking*
(the translation must be the best match) and a gap between matching and unrelated
pairs, not an absolute score like "above 0.9".
"""

import math

import pytest

from shopmate.rag.embeddings import EMBEDDING_DIMENSIONS, E5Embeddings, get_embeddings

pytestmark = pytest.mark.model

# Each Arabic sentence means the same as the English sentence at the same position.
ARABIC = [
    "يمكنك إرجاع المنتج خلال 14 يوماً من تاريخ التوصيل.",
    "التوصيل مجاني لجميع الطلبات.",
    "تأتي أجهزة اللابتوب بكفالة لمدة سنتين.",
    "الدفع نقداً عند الاستلام متاح في جميع المحافظات.",
    "تفتح جميع الفروع يوم الجمعة من الساعة 2 ظهراً حتى 10 مساءً.",
    "يمكنك تقسيط المبلغ على 3 أو 6 أو 12 شهراً.",
]
ENGLISH = [
    "You can return a product within 14 days of the delivery date.",
    "Delivery is free on every order.",
    "Laptops come with a 2-year warranty.",
    "Cash on delivery is available in all governorates.",
    "On Friday, all branches are open from 2 pm to 10 pm.",
    "You can pay in installments over 3, 6 or 12 months.",
]


@pytest.fixture(scope="module")
def embeddings() -> E5Embeddings:
    return get_embeddings()


def dot(a: list[float], b: list[float]) -> float:
    """Cosine similarity, since both vectors have length 1."""
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_vectors_have_the_database_size_and_length_one(embeddings: E5Embeddings) -> None:
    vector = embeddings.embed_query("Hello")

    assert len(vector) == EMBEDDING_DIMENSIONS
    assert math.isclose(math.sqrt(dot(vector, vector)), 1.0, abs_tol=1e-4)


def test_arabic_sentence_is_closest_to_its_english_translation(
    embeddings: E5Embeddings,
) -> None:
    arabic_vectors = embeddings.embed_documents(ARABIC)
    english_vectors = embeddings.embed_documents(ENGLISH)

    matching_scores = []
    unrelated_scores = []
    for i, arabic_vector in enumerate(arabic_vectors):
        scores = [dot(arabic_vector, english_vector) for english_vector in english_vectors]
        best_other = max(score for j, score in enumerate(scores) if j != i)
        print(f"\n{i}: translation {scores[i]:.3f}  best unrelated {best_other:.3f}")

        assert scores[i] > best_other, f"sentence {i}: an unrelated sentence scored higher"
        matching_scores.append(scores[i])
        unrelated_scores.extend(score for j, score in enumerate(scores) if j != i)

    average_matching = sum(matching_scores) / len(matching_scores)
    average_unrelated = sum(unrelated_scores) / len(unrelated_scores)
    print(f"\naverage: translation {average_matching:.3f}  unrelated {average_unrelated:.3f}")

    assert average_matching - average_unrelated > 0.05
