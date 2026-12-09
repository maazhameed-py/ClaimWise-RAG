import re
from importlib.resources import files

from query_api.retrieval import Chunk

SYSTEM_PROMPT = files("query_api").joinpath("answer.txt").read_text(encoding="utf-8")
NOT_FOUND = "NOT_FOUND"
ABSTAIN_ANSWER = "I could not find this in the policy documents."

# gpt-oss sometimes cites as 【1†source】 instead of [1].
_WIDE_CITATION = re.compile(r"【(\d+)[^】]*】")
_CITATION = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


def build_messages(
    question: str, chunks: list[Chunk], max_chars: int
) -> tuple[list[dict[str, str]], int]:
    """Chat messages plus the number of context blocks that fit; the best block always does."""
    blocks: list[str] = []
    for ref, chunk in enumerate(chunks, start=1):
        section = f", {chunk.section}" if chunk.section else ""
        block = f"[{ref}] ({chunk.doc_id}, p. {chunk.page}{section}) {chunk.text}"
        if blocks and sum(map(len, blocks)) + len(block) > max_chars:
            break
        blocks.append(block)
    context = "\n\n".join(blocks)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Context:\n{context}\n\nQuestion: {question}"},
    ]
    return messages, len(blocks)


def resolve_citations(answer: str, blocks: int) -> tuple[str, list[int]]:
    """Rewrite citations as [n], drop numbers with no block, and list the cited refs."""
    cited: set[int] = set()

    def keep_valid(match: re.Match[str]) -> str:
        refs = [int(n) for n in match[1].split(",") if 1 <= int(n) <= blocks]
        cited.update(refs)
        return "".join(f"[{n}]" for n in refs)

    text = _CITATION.sub(keep_valid, _WIDE_CITATION.sub(r"[\1]", answer))
    return re.sub(r"[ \t]+([.,;:])", r"\1", text).strip(), sorted(cited)
