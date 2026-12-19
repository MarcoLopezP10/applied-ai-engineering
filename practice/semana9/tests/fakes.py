"""A fake Gemini client: same shape as `client.embeddings.create(...)`, no key, no network."""

from collections.abc import Callable
from types import SimpleNamespace

import embeddings_demo
import httpx
import numpy as np
import openai

Vectorizer = Callable[[str], list[float]]


def topic_vectorizer(
    topics: dict[str, int], dims: int = embeddings_demo.DIMENSIONES
) -> Vectorizer:
    """Each keyword owns one axis: texts that share a keyword point the same way."""

    def vectorize(text: str) -> list[float]:
        vector = np.full(dims, 0.01)
        for keyword, axis in topics.items():
            if keyword in text.lower():
                vector[axis] += 1.0
        return vector.tolist()

    return vectorize


def api_error(
    status: int, headers: dict[str, str] | None = None
) -> openai.APIStatusError:
    request = httpx.Request("POST", "https://example.test/embeddings")
    response = httpx.Response(status, request=request, headers=headers)
    return openai.APIStatusError(f"HTTP {status}", response=response, body=None)


class FakeEmbeddings:
    def __init__(self, client: "FakeClient") -> None:
        self._client = client

    def create(
        self, *, model: str, input: list[str], dimensions: int
    ) -> SimpleNamespace:
        self._client.calls.append(
            {"model": model, "input": list(input), "dimensions": dimensions}
        )
        if self._client.errors:
            raise self._client.errors.pop(0)
        data = [
            SimpleNamespace(index=i, embedding=self._client.vectorize(text))
            for i, text in enumerate(input)
        ]
        return SimpleNamespace(data=self._client.transform(data))


class FakeClient:
    """Records every call. `errors` are raised first, one per call, then it answers."""

    def __init__(
        self,
        vectorize: Vectorizer | None = None,
        errors: list[Exception] | None = None,
        transform: Callable[[list], list] = lambda data: data,
    ) -> None:
        self.vectorize = vectorize or topic_vectorizer({})
        self.errors = list(errors or [])
        self.transform = transform
        self.calls: list[dict] = []
        self.embeddings = FakeEmbeddings(self)
