"""Phase 4: hybrid (keyword + vector) retrieval, top-k 4-6, returns passages with sources."""


def retrieve(query: str, language: str | None = None, k: int = 5) -> list[dict]:
    raise NotImplementedError  # wrap as LangChain tool 'security_knowledge_search'
