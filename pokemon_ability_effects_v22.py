"""Conservative, cached Korean ability effect fallback from the Korean Pokémon Wiki.

Only extract explicitly labeled game-effect sections from an exact ability article.
Never manufacture a translated effect or cite a page that was not fetched.
"""
import json
import re
from pathlib import Path
from threading import Lock
from bs4 import BeautifulSoup

CACHE = Path(__file__).resolve().parent / 'pokemon_ability_wiki_effect_cache.json'
_LOCK = Lock()
_BAD = re.compile(r'애니메이션|만화|TCG|카드|포켓몬 GO|포켓몬고|포켓몬스터 SPECIAL|영화', re.I)
_GAME = re.compile(r'게임에서의\s*효과|게임에서의\s*성능|게임\s*내\s*효과|특성의\s*효과')


def _read_cache():
    try:
        data = json.loads(CACHE.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _game_effect_from_html(html):
    """Extract only paragraphs/lists beneath an explicit game-effect heading."""
    soup = BeautifulSoup(html or '', 'html.parser')
    for tag in soup.select('script, style, .reference, .mw-editsection, .reflist, nav, table'):
        tag.decompose()
    for heading in soup.find_all(re.compile('^h[2-5]$')):
        label = heading.get_text(' ', strip=True)
        if not _GAME.search(label) or _BAD.search(label):
            continue
        pieces = []
        for node in heading.next_elements:
            if getattr(node, 'name', None) and re.fullmatch('h[2-5]', node.name):
                break
            if getattr(node, 'name', None) not in ('p', 'li'):
                continue
            text = re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()
            if 18 <= len(text) <= 450 and not _BAD.search(text) and text not in pieces:
                pieces.append(text)
            if len(pieces) >= 2:
                break
        if pieces:
            return ' '.join(pieces)[:550]
    return ''


def wiki_ability_effect(name, *, fetcher=None):
    """Return {'text','source','url'} only after exact title + section checks.

    The fetcher can be injected for offline regression tests.
    """
    if not name or name == '한국어 명칭 확인 필요':
        return None
    with _LOCK:
        cached = _read_cache().get(name)
    if cached and cached.get('text') and cached.get('url'):
        return cached
    if fetcher is None:
        from pokemon_external_docs import wiki_request
        fetcher = wiki_request
    try:
        data = fetcher({'action': 'query', 'titles': name, 'prop': 'info', 'inprop': 'url'})
        pages = list(data.get('query', {}).get('pages', {}).values())
        page = next((p for p in pages if p.get('pageid', -1) > 0 and p.get('title', '').strip().casefold() == name.strip().casefold()), None)
        if not page:
            return None
        url = page.get('fullurl', '')
        if not url.startswith('https://pokemon.fandom.com/ko/wiki/'):
            return None
        parsed = fetcher({'action': 'parse', 'pageid': page['pageid'], 'prop': 'text'})
        html = parsed.get('parse', {}).get('text', {}).get('*', '')
        effect = _game_effect_from_html(html)
        if not effect:
            return None
        result = {'text': effect, 'source': '포켓몬 위키 · 게임 효과 문단', 'url': url}
        with _LOCK:
            cache = _read_cache()
            cache[name] = result
            temp = CACHE.with_suffix('.tmp')
            temp.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding='utf-8')
            temp.replace(CACHE)
        return result
    except Exception:
        return None
