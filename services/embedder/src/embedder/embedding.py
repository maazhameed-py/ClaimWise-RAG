from collections.abc import Iterable
from typing import Any, Literal, Protocol

import numpy as np
from numpy.typing import NDArray

# bge retrieval instruction; documents are embedded without it.
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "

Kind = Literal["document", "query"]


class Model(Protocol):
    def embed(self, documents: list[str], batch_size: int) -> Iterable[NDArray[Any]]: ...


def embed(model: Model, texts: list[str], kind: Kind, batch_size: int) -> list[list[float]]:
    """Unit-length vectors in input order, so cosine and dot product agree for every caller."""
    if kind == "query":
        texts = [QUERY_PREFIX + t for t in texts]
    vectors = np.asarray(list(model.embed(texts, batch_size=batch_size)), dtype=np.float32)
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    result: list[list[float]] = (vectors / np.maximum(norms, 1e-12)).tolist()
    return result
