"""Single Korean ability-name resolver: curated offline names + PokéAPI Korean names.
Never invent translations. Cache positive results and negative misses separately.
"""
import json
import os
from pathlib import Path
from functools import lru_cache
import requests

CACHE = Path(__file__).resolve().parent / 'pokemon_abilities_ko_cache.json'
MANUAL_KO = {'aura-guard':'파동의방호','eelevate':'천정부지','fire-mane':'불꽃의갈기'}
USER_AGENT = 'PokemonRAG-Educational/1.0'

@lru_cache(maxsize=1)
def _cache():
    try:
        data=json.loads(CACHE.read_text(encoding='utf-8'))
        return data if isinstance(data,dict) else {}
    except (OSError, ValueError):
        return {}

def _save(data):
    try:
        temp=CACHE.with_suffix('.tmp')
        temp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
        temp.replace(CACHE)
    except OSError:
        pass

def korean_ability(slug, *, allow_network=True):
    from pokemon_quality_v16 import ABILITY_NAMES
    from pokemon_dex_v15 import ABILITY_LABELS
    from pokemon_features import ABILITY_KO
    from pokemon_intents import ABILITY_KO as INTENT_NAMES
    known = MANUAL_KO.get(slug) or ABILITY_NAMES.get(slug) or ABILITY_LABELS.get(slug) or ABILITY_KO.get(slug) or INTENT_NAMES.get(slug)
    if known:
        return known
    cache=_cache()
    if slug in cache:
        return cache[slug] or None
    if not allow_network or os.getenv('POKEMON_ABILITY_ONLINE','1')=='0':
        return None
    try:
        response=requests.get(f'https://pokeapi.co/api/v2/ability/{slug}/',timeout=5,
                              headers={'User-Agent':USER_AGENT})
        response.raise_for_status()
        name=next((item.get('name') for item in response.json().get('names',[])
                   if item.get('language',{}).get('name')=='ko' and item.get('name')),None)
        # Do not cache temporary network failures; missing Korean localization can be cached.
        cache[slug]=name or ''
        _save(cache)
        return name
    except (requests.RequestException,ValueError,KeyError,TypeError):
        return None

def warm_ability_cache():
    from pokemon_features import raw_data
    slugs=sorted({a['name'] for p in raw_data()['pokemon'] for a in p['abilities']})
    unresolved=[]
    for slug in slugs:
        if not korean_ability(slug): unresolved.append(slug)
    return len(slugs),unresolved

if __name__=='__main__':
    total,unresolved=warm_ability_cache()
    print(f'전체 {total}종 / 한국어 이름 확인 {total-len(unresolved)}종 / 미확인 {len(unresolved)}종')
    if unresolved: print('미확인:',', '.join(unresolved))
