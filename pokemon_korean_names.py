"""PokéAPI 공식 한국어 종 이름 CSV를 선택적으로 내려받아 로컬에 캐시한다.

이미 저장된 메타데이터/ChromaDB 색인은 수정하지 않는다.
"""
import csv
import io
import json
from pathlib import Path
from functools import lru_cache

import requests
from pokemon_index_text import POKEMON_KO

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / 'pokemon_names_ko.json'
SOURCE = 'https://raw.githubusercontent.com/PokeAPI/pokeapi/master/data/v2/csv/pokemon_species_names.csv'


def load_names():
    """기존 캐시의 기본 폼 키를 종 이름 키로 보정해 읽는다."""
    result = dict(POKEMON_KO)
    if CACHE.exists():
        try:
            data = json.loads(CACHE.read_text(encoding='utf-8'))
            if isinstance(data, dict):
                result.update({str(k): str(v) for k, v in data.items() if v})
                # 이전 버전에서 pokemon 이름(예: deoxys-normal)을 키로
                # 저장했을 경우 species 이름(deoxys)으로도 접근할 수 있게 한다.
                raw = json.loads((ROOT / 'pokemon_metadata_full.json').read_text(encoding='utf-8'))
                for pokemon in raw.get('pokemon', []):
                    form, species = pokemon.get('name'), pokemon.get('species_name')
                    if pokemon.get('is_default') and form in data and species not in data:
                        result[species] = data[form]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return result


def missing_default_names(records, names):
    """기본 폼 중 한국어 종 이름을 찾을 수 없는 항목."""
    defaults = default_form_names()
    return [r for r in records
            if r['name'] in defaults and r['metadata'].get('species_name') not in names]


def update_names(records):
    """사용자가 명시적으로 요청할 때만 네트워크에 접근한다."""
    response = requests.get(SOURCE, timeout=30, headers={'User-Agent': 'Pokemon-RAG/1.0'})
    response.raise_for_status()
    # 종 ID와 포켓몬 폼 ID는 일치하지 않을 수 있다.
    # 특히 wormadam-plant / shaymin-land처럼 기본 폼 이름 자체가 종 이름과
    # 다른 경우가 있으므로 species_url에서 종 ID를 읽어 매핑한다.
    metadata = json.loads((ROOT / 'pokemon_metadata_full.json').read_text(encoding='utf-8'))
    by_id = {}
    for pokemon in metadata.get('pokemon', []):
        if not pokemon.get('is_default'):
            continue
        url = pokemon.get('species_url', '').rstrip('/')
        species_id = url.rsplit('/', 1)[-1]
        if species_id.isdigit():
            by_id[species_id] = pokemon.get('species_name', pokemon['name'])
    names = {}
    for row in csv.DictReader(io.StringIO(response.text)):
        if row.get('local_language_id') != '3':  # PokéAPI 언어 ID 3 = ko
            continue
        name = by_id.get(row.get('pokemon_species_id', ''))
        if name and row.get('name'):
            names[name] = row['name']
    if not names:
        raise RuntimeError('공식 CSV에서 한국어 이름을 찾지 못했습니다. CSV 구조를 확인하세요.')
    CACHE.write_text(json.dumps(names, ensure_ascii=False, indent=2), encoding='utf-8')
    return len(names)


@lru_cache(maxsize=1)
def default_form_names():
    data = json.loads((ROOT / 'pokemon_metadata_full.json').read_text(encoding='utf-8'))
    return {p['name'] for p in data.get('pokemon', []) if p.get('is_default')}


def display_name(record, names):
    name = record['name']
    species = record['metadata'].get('species_name', name)
    ko = names.get(species)
    if not ko:
        return name  # 번역을 추측하지 않는다.
    if name == species or name in default_form_names():
        return ko
    suffix = name[len(species):].lstrip('-') if name.startswith(species + '-') else name
    if suffix == 'mega':
        return f'메가{ko}'
    if suffix in ('mega-x', 'mega-y'):
        return f'메가{ko} {suffix[-1].upper()}'
    if suffix == 'gmax':
        return f'거다이맥스 {ko}'
    for region, label in [('alola', '알로라'), ('galar', '가라르'),
                          ('hisui', '히스이'), ('paldea', '팔데아')]:
        if suffix == region:
            return f'{label}의 모습 {ko}'
    return f'{ko} ({suffix})'
