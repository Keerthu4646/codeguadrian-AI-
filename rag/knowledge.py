"""Shared RAG helpers: read documents, chunk them, embed text (Phase 4)."""
from __future__ import annotations

import hashlib
import math
import os
import re
from pathlib import Path

DATA = Path(__file__).resolve().parent / 'data'
META_KEYS = {'cwe_id', 'owasp_id', 'topic', 'language', 'severity_hint', 'mandatory'}
MAX_CHARS = 2400            # ~600 tokens per chunk (section 4.6 / Phase 4: 500-800 tokens)
OVERLAP = 300               # ~12% overlap for long sections


def read_document(path: Path) -> dict:
    """Header lines 'Source:' and 'key: value' (META_KEYS) followed by Markdown."""
    lines = path.read_text(encoding='utf-8').splitlines()
    meta = {'source': str(path.relative_to(DATA)).replace('\\', '/'), 'language': 'any', 'mandatory': False}
    i = 0
    while i < len(lines):
        m = re.match(r'^([A-Za-z_]+):\s*(.*)$', lines[i])
        if not m:
            break
        key, value = m.group(1).lower(), m.group(2).strip()
        if key == 'source':
            meta['url'] = value
        elif key in META_KEYS:
            meta[key] = value.lower() == 'true' if key == 'mandatory' else value
        i += 1
    meta['folder'] = path.parent.name
    return {'meta': meta, 'body': '\n'.join(lines[i:]).strip()}


def chunk_document(doc: dict) -> list[dict]:
    """Split on headings, keep the document title with every chunk, split long sections with overlap."""
    body = doc['body']
    title = next((l.lstrip('# ').strip() for l in body.splitlines() if l.startswith('#')), doc['meta']['source'])
    sections = re.split(r'\n(?=#{1,2} )', body)
    pieces, current = [], ''
    for sec in sections:
        if len(current) + len(sec) < MAX_CHARS // 2:       # merge small sections
            current = f'{current}\n{sec}'.strip()
            continue
        if current:
            pieces.append(current)
        current = sec.strip()
    if current:
        pieces.append(current)
    chunks = []
    for p in pieces:
        start = 0
        while start < len(p):
            text = p[start:start + MAX_CHARS]
            chunks.append(text)
            if start + MAX_CHARS >= len(p):
                break
            start += MAX_CHARS - OVERLAP
    out = []
    for n, text in enumerate(chunks):
        content = text if text.lstrip().startswith('#') and title in text else f'{title}\n{text}'
        cid = hashlib.sha1(f"{doc['meta']['source']}#{n}".encode()).hexdigest()[:16]
        out.append({'id': cid, 'title': title, 'content': content, **doc['meta']})
    return out


def load_chunks() -> list[dict]:
    chunks = []
    for path in sorted(DATA.rglob('*.md')):
        if path.name.lower() == 'readme.md':
            continue
        chunks += chunk_document(read_document(path))
    return chunks


# ------------------------------------------------------------------ embeddings
def embed_azure(texts: list[str]) -> list[list[float]]:
    """Azure OpenAI embeddings via the v1 API (EMBED_DEPLOYMENT), batched."""
    import requests
    endpoint = os.environ['AOAI_ENDPOINT'].rstrip('/')
    key = os.environ.get('AOAI_API_KEY')
    if key:
        headers = {'api-key': key}
    else:
        from azure.identity import DefaultAzureCredential
        token = DefaultAzureCredential().get_token('https://cognitiveservices.azure.com/.default').token
        headers = {'Authorization': f'Bearer {token}'}
    out = []
    for i in range(0, len(texts), 16):
        r = requests.post(f'{endpoint}/openai/v1/embeddings', headers=headers, timeout=60,
                          json={'model': os.environ.get('EMBED_DEPLOYMENT', 'embed'), 'input': texts[i:i + 16]})
        r.raise_for_status()
        out += [d['embedding'] for d in sorted(r.json()['data'], key=lambda d: d['index'])]
    return out


def embed_hash(texts: list[str], dims: int = 256) -> list[list[float]]:
    """Offline stand-in for tests only: hashed bag of words. Not semantic."""
    vecs = []
    for t in texts:
        v = [0.0] * dims
        for w in re.findall(r'[a-z0-9_]+', t.lower()):
            v[int(hashlib.md5(w.encode(), usedforsecurity=False).hexdigest(), 16) % dims] += 1.0
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        vecs.append([x / norm for x in v])
    return vecs


def embed(texts: list[str]) -> list[list[float]]:
    if os.environ.get('RAG_EMBEDDER') == 'hash' or not os.environ.get('AOAI_ENDPOINT'):
        return embed_hash(texts)
    return embed_azure(texts)
