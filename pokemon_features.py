"""Local metadata-backed intent resolution, evolution guide and conditional discovery.
No new embeddings or external requests are required for these deterministic features.
"""
import json
import re
from functools import lru_cache
from pathlib import Path

from pokemon_korean_names import load_names, display_name

ROOT = Path(__file__).resolve().parent

@lru_cache(maxsize=1)
def raw_data():
    return json.loads((ROOT / 'pokemon_metadata_full.json').read_text(encoding='utf-8'))


def species_aliases():
    names = load_names()
    return sorted(((alias, slug) for slug in raw_data()['species']
                   for alias in {slug, names.get(slug, '')} if alias), key=lambda p: len(p[0]), reverse=True)


def mentioned_species(question):
    """Return species mentioned in question, longest aliases first, no substring false positives for ASCII."""
    result = []
    for alias, slug in species_aliases():
        if re.search(r'[a-z]', alias, re.I):
            found = re.search(r'(?<![a-z-])' + re.escape(alias) + r'(?![a-z-])', question, re.I)
        else:
            found = alias in question
        if found and slug not in result:
            result.append(slug)
    return result


def is_capability_question(question):
    return bool(re.search(r'메가진화|메가 진화|mega\s*evol', question, re.I) and
                re.search(r'할 수|가능|되나|되나요|되는지|할까|할까요|있어|있나요|진화하면|할 수 있|할 수 없는|여부', question))


def is_evolution_question(question):
    return bool(re.search(r'진화|진화형|진화트리|진화 경로', question))


def evolution_line(species):
    data = raw_data()['species']
    if species not in data:
        return []
    url = data[species].get('evolution_chain_url')
    if not url:
        return [species]
    group = [s for s, item in data.items() if item.get('evolution_chain_url') == url]
    # Stable topological order; branching evolutions share a parent.
    ordered = []
    pending = set(group)
    while pending:
        ready = sorted((s for s in pending if data[s].get('evolves_from_species') not in pending),
                       key=lambda s: data[s]['id'])
        if not ready:
            break
        ordered.extend(ready)
        pending.difference_update(ready)
    return ordered


def mega_forms(species, records):
    return [r for r in records if r['metadata'].get('species_name') == species and
            re.search(r'-mega(?:-[xy])?$', r['name'])]


def evolution_guide(species, records):
    """Return deterministic, source-backed guide. Source IDs correspond to PokéAPI records."""
    data = raw_data()['species']
    names = load_names()
    if species not in data:
        return None
    line = evolution_line(species)
    by_name = {r['name']: r for r in records}
    lines, evidence = [], []
    def label(s):
        return names.get(s, s)
    for s in line:
        item = data[s]
        parent = item.get('evolves_from_species')
        parent_label = label(parent) if parent else '기본 단계'
        lines.append(f'- **{label(s)}** — {parent_label}' + ('에서 진화' if parent else ''))
        default = next((v['pokemon_name'] for v in item.get('varieties', []) if v.get('is_default')), None)
        rec = by_name.get(default)
        if rec:
            evidence.append({'id': f'M{len(evidence)+1}', 'source':'PokéAPI',
                             'title': label(s), 'url': item['api_url'],
                             'content': rec['text']})
    mega = [(s, mega_forms(s, records)) for s in line]
    mega = [(s, forms) for s, forms in mega if forms]
    if mega:
        lines.append('**메가진화가 가능한 진화 단계**')
        for s, forms in mega:
            forms_text = ', '.join(display_name(r, names) for r in forms)
            lines.append(f'- {label(s)} → {forms_text}')
            for rec in forms:
                evidence.append({'id': f'M{len(evidence)+1}', 'source': 'PokéAPI',
                                 'title': display_name(rec, names),
                                 'url': f'https://pokeapi.co/api/v2/pokemon/{rec["name"]}/',
                                 'content': rec['text']})
    else:
        lines.append('현재 수집된 메타데이터에서 이 진화 계열의 메가진화 폼을 찾지 못했습니다.')
    # Evolution relationships are from species endpoints, not the pokemon form records.
    evidence.append({'id': f'M{len(evidence)+1}', 'source': 'PokéAPI',
                     'title': '진화 계열 종 정보', 'url': data[species]['api_url'],
                     'content': '진화 계열: ' + ', '.join(line)})
    return {'text': f'**{label(species)}의 진화 안내**\n\n' + '\n'.join(lines), 'evidence': evidence,
            'line': line, 'mega': mega}


TYPE_KO = {'normal':'노말','fire':'불꽃','water':'물','electric':'전기','grass':'풀',
 'ice':'얼음','fighting':'격투','poison':'독','ground':'땅','flying':'비행','psychic':'에스퍼',
 'bug':'벌레','rock':'바위','ghost':'고스트','dragon':'드래곤','dark':'악','steel':'강철','fairy':'페어리'}
ABILITY_KO = {'lightning-rod':'피뢰침','levitate':'부유','intimidate':'위협',
 'static':'정전기','overgrow':'심록','blaze':'맹화','torrent':'급류',
 'chlorophyll':'엽록소','thick-fat':'두꺼운지방','adaptability':'적응력',
 'pressure':'프레셔','prankster':'짓궂은마음','sturdy':'옹골참'}


STAT_KO = {'체력':'hp', 'HP':'hp', '공격':'attack', '방어':'defense',
           '특수공격':'special-attack', '특공':'special-attack',
           '특수방어':'special-defense', '특방':'special-defense', '스피드':'speed', '속도':'speed'}


def _numeric_condition(question):
    """Parse one explicit numeric filter. Units match PokéAPI metadata."""
    specs = [
        (r'(?:몸무게|무게|체중)', 'weight_hg', {'kg': 10, '킬로그램': 10, 'g': .01, '그램': .01}),
        (r'(?:키|신장|높이)', 'height_dm', {'cm': .1, '센티미터': .1, 'm': 10, '미터': 10}),
    ]
    for key, value in STAT_KO.items():
        specs.append((re.escape(key), 'stat:' + value, {'': 1}))
    for label, field, units in specs:
        unit_pat = '|'.join(re.escape(u) for u in sorted((u for u in units if u), key=len, reverse=True))
        unit_pat = f'(?:{unit_pat})' if unit_pat else ''
        pattern = (r'(?<![가-힣a-zA-Z])(?:' + label + r')\s*(?:가|이|은|는|도|값이|수치가)?\s*'
                   r'(?:\s*(?P<pre>최대|최소|이상|이하|초과|미만|보다\s*작|보다\s*크|같|정확히))?'
                   r'\s*(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>' + unit_pat + r')?'
                   r'\s*(?P<post>이하|이상|미만|초과|보다\s*작(?:은|다)?|보다\s*크(?:다|거나)?|이내|까지|인|이다|정도|미만인|이하인)?')
        m = re.search(pattern, question, re.I)
        if not m:
            continue
        unit = (m.group('unit') or '').lower()
        if field == 'weight_hg' and not unit:
            continue  # Don't assume kg without an explicit unit.
        if field == 'height_dm' and not unit:
            continue
        factor = units.get(unit)
        if factor is None:
            continue
        value = float(m.group('num')) * factor
        relation = ((m.group('pre') or '') + ' ' + (m.group('post') or '')).strip()
        if any(w in relation for w in ('이하','최대','이내','까지')): op = '<='
        elif any(w in relation for w in ('미만','작')): op = '<'
        elif any(w in relation for w in ('이상','최소')): op = '>='
        elif any(w in relation for w in ('초과','크')): op = '>'
        elif any(w in relation for w in ('정확히','같')): op = '=='
        else: continue
        return {'field': field, 'op': op, 'value': value, 'display': m.group(0).strip()}
    return None


def _all_numeric_conditions(question):
    """Parse multiple numeric clauses, refusing clauses with unknown comparisons."""
    parts = re.split(r"\s*(?:이면서|이거나|그리고|이며|이고|,|\s+및\s+)\s*", question)
    conditions = []
    for part in parts:
        condition = _numeric_condition(part)
        if condition and not any(c["field"] == condition["field"] and c["op"] == condition["op"] and c["value"] == condition["value"] for c in conditions):
            conditions.append(condition)
    return conditions

def parse_conditions(question):
    """Extract AND filters from a supported subset of Korean natural language."""
    types = [en for en, ko in TYPE_KO.items() if re.search(r'(?<![가-힣])'+re.escape(ko)+r'\s*타입', question)]
    abilities = [en for en, ko in ABILITY_KO.items() if ko in question or en in question.lower()]
    if types:
        for en, ko in TYPE_KO.items():
            if en not in types and re.search(re.escape(ko)+r'\s*(?:이면서|이고|과|와|/|,)', question):
                types.append(en)
    return {'types': types, 'abilities': abilities, 'numeric': _numeric_condition(question), 'numerics': _all_numeric_conditions(question), 'unsupported': bool(re.search(r'이거나|\bOR\b|또는|제외|아닌|빼고|않는', question, re.I))}


def is_discovery_question(question):
    """Require a discovery intent and at least one understood condition."""
    if not re.search(r'포켓몬|찾아|검색|목록|보여|알려|추천|누가|어떤', question):
        return False
    cond = parse_conditions(question)
    return bool(cond['types'] or cond['abilities'] or cond['numerics'])


def _compare(a, op, b):
    return {'<=':lambda: a <= b, '<':lambda: a < b,
            '>=':lambda: a >= b, '>':lambda: a > b,
            '==':lambda: a == b}[op]()


def conditional_search(question, limit=None):
    cond = parse_conditions(question)
    if cond['unsupported'] or not (cond['types'] or cond['abilities'] or cond['numerics']):
        return [], cond
    names = load_names()
    result = []
    for item in raw_data()['pokemon']:
        if not item.get('is_default'):
            continue
        if not set(cond['types']).issubset({t['name'] for t in item['types']}):
            continue
        if not set(cond['abilities']).issubset({a['name'] for a in item['abilities']}):
            continue
        passed = True
        for num in cond['numerics']:
            field = num['field']
            val = item['stats'].get(field[5:]) if field.startswith('stat:') else item.get(field)
            if val is None or not _compare(val, num['op'], num['value']):
                passed = False
                break
        if not passed:
            continue
        result.append({'name':item['name'], 'species':item['species_name'],
                       'label':names.get(item['species_name'],item['name']),
                       'url':item['api_url'], 'weight_kg':item['weight_hg']/10,
                       'height_m':item['height_dm']/10,
                       'types':[t['name'] for t in item['types']],
                       'abilities':[a['name'] for a in item['abilities']]})
    result.sort(key=lambda x: x['label'])
    return (result if limit is None else result[:limit]), cond

# v12: compositional OR and simple exclusion filters. Each OR branch uses AND filters.
_original_conditional_search = conditional_search

def conditional_search(question, limit=None):
    """Union OR branches, subtract exclusions; refuse ambiguous clauses."""
    if not re.search(r'이거나|또는|\bOR\b|제외|빼고|아닌|않는', question, re.I):
        return _original_conditional_search(question, limit)
    parts = re.split(r'\s*(?:이거나|또는|\bOR\b)\s*', question, flags=re.I)
    union = {}
    for part in parts:
        # E.g. '전기 타입이면서 비행 타입은 제외' -> keep electric, remove flying.
        negatives = re.findall(r'((?:[가-힣]+\s*타입)|(?:[가-힣]+\s*특성))\s*(?:은|는|을|를)?\s*(?:제외|빼고|아닌|않는)', part)
        base = part
        for phrase in negatives:
            base = re.sub(re.escape(phrase)+r'\s*(?:은|는|을|를)?\s*(?:제외|빼고|아닌|않는)', '', base)
        if re.search(r'제외|빼고|아닌|않는', base):
            return [], {'unsupported':True, 'types':[], 'abilities':[], 'numerics':[]}
        positive = parse_conditions(base)
        if positive['unsupported']:
            return [], dict(positive, unsupported=True)
        if positive['types'] or positive['abilities'] or positive['numerics']:
            matches, _ = _original_conditional_search(base)
            union.update((m['name'],m) for m in matches)
        elif not negatives:
            return [], {'unsupported':True, 'types':[], 'abilities':[], 'numerics':[]}
        if negatives:
            # An exclusion without positive filter means the entire default-form universe.
            if not union and not (positive['types'] or positive['abilities'] or positive['numerics']):
                all_items = raw_data()['pokemon']
                names = load_names()
                for item in all_items:
                    if item.get('is_default'):
                        union[item['name']] = {'name':item['name'],'species':item['species_name'],
                            'label':names.get(item['species_name'],item['name']), 'url':item['api_url'],
                            'weight_kg':item['weight_hg']/10,'height_m':item['height_dm']/10,
                            'types':[t['name'] for t in item['types']],
                            'abilities':[a['name'] for a in item['abilities']]}
            for phrase in negatives:
                negative = parse_conditions(phrase)
                if not (negative['types'] or negative['abilities']):
                    return [], {'unsupported':True, 'types':[], 'abilities':[], 'numerics':[]}
                for name, item in list(union.items()):
                    if (set(negative['types']).issubset(item['types']) and
                        set(negative['abilities']).issubset(item['abilities'])):
                        del union[name]
    result = sorted(union.values(), key=lambda x:x['label'])
    return (result if limit is None else result[:limit]), {'unsupported':False,'composite':True,
            'types':['복합 조건'], 'abilities':[], 'numerics':[]}

_original_is_discovery_question = is_discovery_question
def is_discovery_question(question):
    return _original_is_discovery_question(question) or (
        bool(re.search(r'포켓몬|찾아|검색|목록|보여|추천',question)) and
        bool(re.search(r'제외|빼고|아닌|않는',question)) and
        bool(re.search(r'타입|특성',question)))
