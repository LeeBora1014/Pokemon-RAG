"""기능: 한국어 포켓몬 위키 검색, 문서 수집, 분리 색인."""
import hashlib
from pathlib import Path
from threading import Lock
import json
import os
import re
import time
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
import mwparserfromhell
import chromadb
from langchain_chroma import Chroma
from langchain_openai import ChatOpenAI
from pokemon_vector_store import get_embeddings, PERSIST_DIRECTORY

WIKI_API = os.getenv('POKEMON_WIKI_API', 'https://pokemon.fandom.com/ko/api.php')
DOC_COLLECTION = 'pokemon_documents'
_CACHE_LOCK = Lock()
CACHE_FILE = Path(__file__).resolve().parent / 'wiki_search_cache.json'
PAGE_CACHE_FILE = Path(__file__).resolve().parent / 'wiki_page_cache.json'
USER_AGENT = os.getenv('WIKI_USER_AGENT', 'Pokemon-RAG/1.0 (educational project; contact: set WIKI_USER_AGENT)')


def llm():
    key = os.getenv('OPENAI_API_KEY', '').strip()
    if not key:
        raise RuntimeError('OPENAI_API_KEY가 없습니다.')
    return ChatOpenAI(model=os.getenv('CHAT_MODEL', 'gpt-4o-mini'), api_key=key,
                      base_url=os.getenv('OPENAI_BASE_URL', 'https://api.openai.com/v1'), temperature=0)


def extract_search_terms(question, selected_names):
    """기능. 실패 시 명시적이고 보수적인 키워드로 대체."""
    prompt = ('포켓몬 위키 검색어 추출기입니다. 질문에서 관련 포켓몬과 형태 이름을 우선하여 '
              '검색어 1~3개를 JSON 배열 문자열로만 출력하세요. 영어 API 식별자보다 한국어 이름을 우선하세요. '
              '없는 포켓몬 이름을 만들어내지 마세요.\n'
              f'확정된 이름 후보: {selected_names}\n질문: {question}')
    try:
        result = llm().invoke(prompt).content
        match = re.search(r'\[[\s\S]*?\]', str(result))
        terms = json.loads(match.group()) if match else []
        terms = [x.strip() for x in terms if isinstance(x, str) and x.strip()]
        if terms:
            print(f'[기능] 추출 검색어: {terms[:3]}')
            return terms[:3]
    except Exception as exc:
        print(f'[기능 주의] LLM 검색어 추출 실패: {exc}')
    fallback = (selected_names or [question])[:3]
    print(f'[기능] 대체 검색어: {fallback}')
    return fallback


def wiki_request(params):
    parsed = urlparse(WIKI_API)
    if parsed.scheme != 'https' or parsed.hostname != 'pokemon.fandom.com' or parsed.path != '/ko/api.php':
        raise ValueError('포켓몬 위키의 공식 API URL만 허용합니다.')
    r = requests.get(WIKI_API, params={'format': 'json', **params},
                     headers={'User-Agent': USER_AGENT}, timeout=15)
    r.raise_for_status()
    data = r.json()
    if 'error' in data:
        raise RuntimeError(f'Wiki API 오류: {data["error"]}')
    return data


def search_wiki(terms, limit=3):
    """Cache successful query results by term and limit (N기능)."""
    candidates = {}
    with _CACHE_LOCK:
        try:
            cache = json.loads(CACHE_FILE.read_text(encoding='utf-8')) if CACHE_FILE.exists() else {}
        except (OSError, ValueError):
            cache = {}
        dirty = False
        for term in terms:
            key = f'{limit}:{term.strip().casefold()}'
            if key in cache:
                found = cache[key]
                print(f'[기능] 캐시 사용: {term!r}')
            else:
                data = wiki_request({'action': 'query', 'list': 'search', 'srsearch': term,
                                     'srnamespace': 0, 'srlimit': limit})
                found = [{'pageid': item['pageid'], 'title': item['title']}
                         for item in data.get('query', {}).get('search', [])]
                cache[key] = found
                dirty = True
                time.sleep(max(0.0, float(os.getenv('WIKI_REQUEST_DELAY', '0.5'))))
            for item in found:
                candidates[item['pageid']] = {'pageid': item['pageid'], 'title': item['title']}
        if dirty:
            temp = CACHE_FILE.with_suffix('.tmp')
            temp.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding='utf-8')
            temp.replace(CACHE_FILE)
    return list(candidates.values())


def _clean_html(html):
    soup = BeautifulSoup(html or '', 'html.parser')
    for element in soup.select('script, style, nav, footer, .mw-editsection, .reference, .reflist, .toc'):
        element.decompose()
    return re.sub(r'\n{3,}', '\n\n', soup.get_text('\n', strip=True)).strip()


def _clean_wikitext(source):
    """원문 위키텍스트에서 본문과 정보상자 주요 필드를 추출한다."""
    code = mwparserfromhell.parse(source or '')
    fields = []
    for template in code.filter_templates(recursive=True):
        for param in template.params:
            key = str(param.name).strip()
            if re.search(r'이름|타입|특성|진화|영어|일본|도감|분류|폼|모습', key):
                val = mwparserfromhell.parse(str(param.value)).strip_code(normalize=True, collapse=True).strip()
                if val and len(val) < 250:
                    fields.append(f'{key}: {val}')
    plain = code.strip_code(normalize=True, collapse=False)
    return re.sub(r'\n{3,}', '\n\n', '\n'.join(fields[:80]) + '\n' + plain).strip()


def _fetch_page_content(pageid):
    """extracts 확장 기능 미지원 시 parse HTML, revisions 위키텍스트 순으로 시도."""
    data = wiki_request({'action': 'query', 'prop': 'extracts|info', 'explaintext': 1,
                         'exsectionformat': 'plain', 'inprop': 'url', 'pageids': pageid})
    page = data.get('query', {}).get('pages', {}).get(str(pageid), {})
    content = re.sub(r'\n{3,}', '\n\n', page.get('extract', '') or '').strip()
    if len(content) >= 100:
        return page, content, 'extracts'
    print(f'[기능] extracts 본문 {len(content)}자 → parse HTML 대체 시도 (pageid={pageid})')
    try:
        parsed = wiki_request({'action': 'parse', 'pageid': pageid, 'prop': 'text'})
        html = parsed.get('parse', {}).get('text', {}).get('*', '')
        content = _clean_html(html)
        if len(content) >= 100:
            return page, content, 'parse HTML'
        print(f'[기능] parse HTML 본문 {len(content)}자 → revisions 대체 시도')
    except Exception as exc:
        print(f'[기능] parse HTML 실패: {type(exc).__name__}: {exc}')
    try:
        raw = wiki_request({'action': 'query', 'prop': 'revisions', 'rvprop': 'content',
                            'rvslots': 'main', 'pageids': pageid})
        item = raw.get('query', {}).get('pages', {}).get(str(pageid), {})
        rev = (item.get('revisions') or [{}])[0]
        source = rev.get('slots', {}).get('main', {}).get('*', rev.get('*', ''))
        content = _clean_wikitext(source)
        if len(content) >= 100:
            return page, content, 'revisions wikitext'
        print(f'[기능] revisions 본문 {len(content)}자')
    except Exception as exc:
        print(f'[기능] revisions 실패: {type(exc).__name__}: {exc}')
    return page, '', 'none'


def fetch_wiki_pages(candidates):
    """Reuse previously fetched page bodies, not only search result lists."""
    try:
        cache = json.loads(PAGE_CACHE_FILE.read_text(encoding='utf-8')) if PAGE_CACHE_FILE.exists() else {}
    except (OSError, ValueError):
        cache = {}
    pages = []
    changed = False
    for item in candidates:
        key = str(item['pageid'])
        if key in cache:
            pages.append(cache[key])
            continue
        page, content, method = _fetch_page_content(item['pageid'])
        if len(content) < 100:
            continue
        url = page.get('fullurl', '')
        if not url.startswith('https://pokemon.fandom.com/ko/wiki/'):
            continue
        entry = {'pageid': item['pageid'], 'title': page.get('title', item['title']),
                 'url': url, 'content': content}
        pages.append(entry)
        cache[key] = entry
        changed = True
        time.sleep(max(0.0, float(os.getenv('WIKI_REQUEST_DELAY', '0.5'))))
    if changed:
        temp = PAGE_CACHE_FILE.with_suffix('.tmp')
        temp.write_text(json.dumps(cache, ensure_ascii=False), encoding='utf-8')
        temp.replace(PAGE_CACHE_FILE)
    print(f'[기능] 본문 확보 {len(pages)}/{len(candidates)}건')
    return pages


def select_relevant_pages(question, pages, selected_names):
    """기능 후보 선별: LLM이 문서 제목과 발췌만 보고 관련성 판단."""
    if not pages:
        return []
    preview = [{'pageid': p['pageid'], 'title': p['title'], 'excerpt': p['content'][:500]} for p in pages]
    prompt = ('질문에 대한 근거로 직접 관련 있는 포켓몬 위키 문서만 선택하세요. '
              '선택한 pageid 정수들의 JSON 배열만 출력하세요. 관련 없는 페이지는 제외하세요. '
              '불확실하면 빈 배열을 반환하세요.\n'
              f'질문: {question}\n확정된 포켓몬: {selected_names}\n후보: {json.dumps(preview, ensure_ascii=False)}')
    try:
        answer = str(llm().invoke(prompt).content)
        match = re.search(r'\[[\s\S]*?\]', answer)
        ids = set(json.loads(match.group())) if match else set()
        chosen = [p for p in pages if p['pageid'] in ids]
        # Prefer the selected Pokémon's own article if it is in the retrieved candidates.
        for page in pages:
            if any(page['title'].strip() == name for name in selected_names) and page not in chosen:
                chosen.insert(0, page)
        print(f'[기능] LLM 선별 {len(chosen)}/{len(pages)}건: {[p["title"] for p in chosen]}')
        return chosen
    except Exception as exc:
        print(f'[기능 주의] 후보 선별 실패, 외부 문서 사용 생략: {exc}')
        return []


def chunk_text(text, chunk_size=None, overlap=None):
    chunk_size = int(os.getenv('WIKI_CHUNK_SIZE', '1100')) if chunk_size is None else chunk_size
    overlap = int(os.getenv('WIKI_CHUNK_OVERLAP', '150')) if overlap is None else overlap
    if chunk_size <= 0 or overlap < 0 or overlap >= chunk_size:
        raise ValueError('overlap은 chunk_size보다 작아야 합니다.')
    start = 0
    while start < len(text):
        end = min(start + chunk_size, len(text))
        yield text[start:end]
        if end == len(text):
            break
        start = end - overlap


def index_wiki_pages(pages, related_ids):
    """기능: 별도 컬렉션. 동일 문서/청크는 ID로 중복 방지."""
    client = chromadb.PersistentClient(path=str(PERSIST_DIRECTORY))
    store = Chroma(client=client, collection_name=DOC_COLLECTION, embedding_function=get_embeddings())
    ids, texts, metas = [], [], []
    for page in pages:
        for index, chunk in enumerate(chunk_text(page['content'])):
            digest = hashlib.sha256(chunk.encode('utf-8')).hexdigest()[:16]
            doc_id = f'wiki-{page["pageid"]}-{index}-{digest}'
            ids.append(doc_id)
            texts.append(f'문서 제목: {page["title"]}\n{chunk}')
            metas.append({'item_id': doc_id, 'source': 'Pokemon Wiki (Fandom)',
                          'source_url': page['url'], 'title': page['title'],
                          'page_id': int(page['pageid']), 'chunk_index': index,
                          'related_pokemon_ids': ','.join(related_ids),
                          'license': 'CC BY-SA 3.0 (페이지별 확인 필요)', 'record_type': 'external_document'})
    existing = set()
    for offset in range(0, len(ids), 200):
        existing.update(store._collection.get(ids=ids[offset:offset + 200], include=[])['ids'])
    missing = [i for i, value in enumerate(ids) if value not in existing]
    if missing:
        store.add_texts(texts=[texts[i] for i in missing], metadatas=[metas[i] for i in missing], ids=[ids[i] for i in missing])
    print(f'[기능] 입력 청크 {len(ids)}건 / 기존 {len(ids)-len(missing)}건 / 신규 {len(missing)}건 / 컬렉션 전체 {store._collection.count()}건')
    return store, len(missing)
