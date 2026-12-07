"""Ability effect resolver. Never present English API descriptions as verified Korean translations.

Curated Korean text takes priority. PokéAPI Korean effect entries are used if provided.
English-only descriptions are not auto-translated or cited as Korean facts.
"""
from functools import lru_cache
import requests

@lru_cache(maxsize=512)
def _api_effect(slug):
    try:
        res = requests.get(f'https://pokeapi.co/api/v2/ability/{slug}/', timeout=3,
                           headers={'User-Agent':'PokemonRAG-Educational/1.0'})
        res.raise_for_status()
        data=res.json()
        for entry in data.get('effect_entries', []):
            if entry.get('language', {}).get('name') == 'ko' and entry.get('effect'):
                return entry['effect']
        for entry in data.get('flavor_text_entries', []):
            if entry.get('language', {}).get('name') == 'ko' and entry.get('flavor_text'):
                return entry['flavor_text'].replace('\n',' ')
    except (requests.RequestException, ValueError, TypeError, KeyError):
        pass
    return ''

def get_effect(slug, curated):
    if slug in curated:
        return {'text':curated[slug], 'source':'로컬 게임 특성 효과 요약'}
    effect=_api_effect(slug)
    return {'text':effect, 'source':'PokéAPI 한국어 특성 설명'} if effect else {'text':'','source':''}
