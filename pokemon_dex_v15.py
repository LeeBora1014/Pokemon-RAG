"""PokéAPI official species pokedex_numbers; not included in offline v14 JSON.
Caches successful network responses; never guesses regional numbers.
"""
import json
import re
from functools import lru_cache
from pathlib import Path
import requests
from pokemon_features import raw_data
from pokemon_korean_names import load_names

CACHE = Path(__file__).resolve().parent / 'pokedex_numbers_cache.json'
POKEDEX_LABELS = {
 'national':'전국도감', 'kanto':'관동도감', 'original-johto':'성도도감 (금·은)',
 'updated-johto':'성도도감 (하트골드·소울실버)', 'hoenn':'호연도감 (루비·사파이어)',
 'updated-hoenn':'호연도감 (오메가루비·알파사파이어)',
 'original-sinnoh':'신오도감 (디아루가·펄기아)', 'extended-sinnoh':'신오도감 (플라티나)',
 'updated-unova':'하나도감 (블랙2·화이트2)', 'original-unova':'하나도감 (블랙·화이트)',
 'kalos-central':'칼로스 센트럴도감','kalos-coastal':'칼로스 코스트도감','kalos-mountain':'칼로스 마운틴도감',
 'original-alola':'알로라도감 (썬·문)','updated-alola':'알로라도감 (울트라썬·울트라문)',
 'original-melemele':'멜레멜레도감 (썬·문)','original-akala':'아칼라도감 (썬·문)',
 'original-ulaula':'울라울라도감 (썬·문)','original-poni':'포니도감 (썬·문)',
 'updated-melemele':'멜레멜레도감 (울트라)', 'updated-akala':'아칼라도감 (울트라)',
 'updated-ulaula':'울라울라도감 (울트라)', 'updated-poni':'포니도감 (울트라)',
 'galar':'가라르도감 (소드·실드)', 'isle-of-armor':'갑옷섬도감', 'crown-tundra':'왕관설원도감',
 'hisui':'히스이도감 (레전드 아르세우스)', 'paldea':'팔데아도감 (스칼렛·바이올렛)',
 'kitakami':'북신도감', 'blueberry':'블루베리도감',
 'letsgo-kanto':'관동도감 (레츠고)',
 'lumiose-city':'미르시티도감', 'conquest-gallery':'포켓몬+노부나가의 야망 갤러리',
}
ABILITY_LABELS={'poison-touch':'독수','gluttony':'먹보','power-of-alchemy':'과학의힘',
 'illusion':'일루전','immunity':'면역','thick-fat':'두꺼운지방','strong-jaw':'옹골찬턱',
 'shell-armor':'조가비갑옷','swift-swim':'쓱쓱','overcoat':'방진',
 'protean':'변환자재','torrent':'급류','static':'정전기','lightning-rod':'피뢰침',
 'levitate':'부유','pressure':'프레셔','anticipation':'위험예지'}
def ability_label(name):
    from pokemon_quality_v16 import ability_name
    from pokemon_abilities_ko_v19 import korean_ability
    return korean_ability(name) or '한국어 명칭 확인 필요'

@lru_cache(maxsize=1)
def _cached():
    if CACHE.exists():
        try:return json.loads(CACHE.read_text(encoding='utf-8'))
        except (ValueError,OSError):pass
    return {}

def species_dex_numbers(species):
    """Returns (entries, error). On offline miss returns no entries and an explicit error."""
    if species not in raw_data()['species']:return [], '수집되지 않은 포켓몬입니다.'
    cache=_cached()
    if species not in cache:
        url=f'https://pokeapi.co/api/v2/pokemon-species/{species}/'
        try:
            r=requests.get(url,timeout=6,headers={'User-Agent':'PokemonRAG-Educational/1.0'})
            r.raise_for_status()
            cache[species]=r.json().get('pokedex_numbers',[])
            try:
                tmp=CACHE.with_suffix('.tmp')
                tmp.write_text(json.dumps(cache,ensure_ascii=False),encoding='utf-8')
                tmp.replace(CACHE)
            except OSError:pass
        except requests.RequestException:
            return [],'PokéAPI 연결에 실패하여 지방별 도감 번호를 불러오지 못했습니다. 인터넷 연결 후 다시 시도해 주세요.'
    items=[]
    for item in cache[species]:
        slug=item['pokedex']['name']; n=item['entry_number']
        items.append({'slug':slug,'name':POKEDEX_LABELS.get(slug,'도감 명칭 확인 필요'),'number':n,'url':item['pokedex']['url']})
    items.sort(key=lambda d:(d['slug']!='national',d['name'],d['number']))
    return items,None

def dex_question(question):
    return bool(re.search(r'도감\s*(?:번호|넘버)|지방별\s*도감|각\s*지방.*도감|등장한\s*도감|모든\s*도감',question))

def dex_answer(question,species):
    if not species or not dex_question(question):return None
    entries,error=species_dex_numbers(species)
    name=load_names().get(species,species)
    national=raw_data()['species'][species]['id']
    if error:
        return f'**{name}**의 전국도감 번호는 **No.{national:04d}**입니다.\n\n{error}', []
    # If specifically requested national only, keep concise.
    if re.search(r'전국\s*도감',question) and not re.search(r'모든|전체|지방|등장',question):
        entries=[e for e in entries if e['slug']=='national']
    if not entries:
        return f'**{name}**의 전국도감 번호는 **No.{national:04d}**입니다. 지방별 등재 기록은 확인되지 않았습니다.', []
    lines=[f'**{name}**의 도감 번호입니다.']
    for e in entries:
        lines.append(f'- **{e["name"]}**: No.{e["number"]:04d} [M1]')
    evidence=[{'id':'M1','source':'PokéAPI','title':f'{name} 도감 등재 정보',
               'url':f'https://pokeapi.co/api/v2/pokemon-species/{species}/','content':str(entries)}]
    return '\n'.join(lines),evidence

# Explicit regional-dex-number lookup. PokeAPI pokedex entries are version-specific;
# an ambiguous regional name must not silently choose a different game's numbering.
REGIONAL_QUERY_NAMES = {
 '가라르':'galar', '히스이':'hisui', '팔데아':'paldea',
 '갑옷섬':'isle-of-armor', '왕관설원':'crown-tundra',
 '북신':'kitakami', '블루베리':'blueberry',
 '관동':'kanto', '칼로스 센트럴':'kalos-central',
 '칼로스 코스트':'kalos-coastal', '칼로스 마운틴':'kalos-mountain',
}
AMBIGUOUS_REGION_NAMES={'성도','호연','신오','하나','알로라'}

def regional_number_intent(question):
    m=re.search(r'(?:도감\s*(?:번호\s*)?#?0*(\d{1,4})\s*번?|#0*(\d{1,4})\s*번?)',question)
    if not m:return None
    n=int(m.group(1) or m.group(2))
    for label,slug in REGIONAL_QUERY_NAMES.items():
        if label in question:return (slug,n,None)
    for label in AMBIGUOUS_REGION_NAMES:
        if label in question:return (None,n,f'{label} 지역은 게임 버전에 따라 도감 번호가 달라집니다. 포켓몬 이름을 입력해 전체 등재 번호를 확인하거나 게임 버전을 지정해 주세요.')
    return None

@lru_cache(maxsize=128)
def regional_number_species(slug,number):
    try:
        response=requests.get(f'https://pokeapi.co/api/v2/pokedex/{slug}/',timeout=8,
                              headers={'User-Agent':'PokemonRAG-Educational/1.0'})
        response.raise_for_status()
        for entry in response.json().get('pokemon_entries',[]):
            if entry['entry_number']==number:
                return entry['pokemon_species']['name'],None
        return None,'해당 지방 도감 번호의 포켓몬을 찾지 못했습니다.'
    except requests.RequestException:
        return None,'지방 도감 API에 연결하지 못했습니다. 인터넷 연결 후 다시 시도해 주세요.'
