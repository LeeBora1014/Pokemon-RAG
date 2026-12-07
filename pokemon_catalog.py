"""Deterministic national Pokédex, generation, and regional variety discovery.
Generation is the species' debut generation (not the generation of a regional variety).
"""
import re
from pokemon_features import raw_data, TYPE_KO
from pokemon_korean_names import load_names

GENERATIONS = {'i':1,'ii':2,'iii':3,'iv':4,'v':5,'vi':6,'vii':7,'viii':8,'ix':9}
REGIONS = {'알로라':'alola','가라르':'galar','히스이':'hisui','팔데아':'paldea'}


def catalog_intent(question):
    q = question.strip()
    region = next((key for key in REGIONS if key in q), None)
    # Regional queries only if the user requests a set, not a specific named species.
    if region and re.search(r'리전폼|리전 폼|지방의 모습|지역(?:별)?\s*폼|리전\s*모습',q):
        if re.search(r'어떤|누가|있는 포켓몬|목록|전부|모두|알려|보여|찾아',q):
            return ('region', region)
    gen = re.search(r'(?<!\d)([1-9])\s*세대',q)
    if gen and re.search(r'포켓몬|목록|종|알려|보여|찾아|몇',q):
        return ('generation', int(gen.group(1)))
    number = re.search(r'(?:전국\s*)?(?:도감\s*)?(?:번호|No\.?|#)\s*[:：제]?\s*0*(\d{1,4})\s*번?',q,re.I)
    if not number:
        number = re.search(r'(?:전국\s*)?도감\s*0*(\d{1,4})\s*번',q)
    if number:
        return ('number', int(number.group(1)))
    return None


def catalog_search(question):
    intent = catalog_intent(question)
    if not intent:return None
    kind, value = intent
    data = raw_data(); names = load_names()
    species = data['species']; defaults = {p['species_name']:p for p in data['pokemon'] if p.get('is_default')}
    results=[]
    for slug, entry in species.items():
        if slug not in defaults:continue
        if kind=='generation' and GENERATIONS.get(entry.get('generation','').replace('generation-',''))!=value:continue
        if kind=='number' and entry['id']!=value:continue
        regional=[]
        if kind=='region':
            regional=[p for p in data['pokemon'] if p['species_name']==slug and p['name'].endswith('-'+REGIONS[value])]
            if not regional:continue
        p=defaults[slug]
        results.append({'name':p['name'],'species':slug,'label':names.get(slug,slug),
            'dex_number':entry['id'],'generation':GENERATIONS.get(entry.get('generation','').replace('generation-','')),
            'url':entry['api_url'], 'types':[t['name'] for t in p['types']],
            'height_m':p['height_dm']/10,'weight_kg':p['weight_hg']/10,
            'regional_forms':[{'name':x['name'],'url':x['api_url'], 'types':[t['name'] for t in x['types']]} for x in regional]})
    results.sort(key=lambda x:x['dex_number'])
    return results, {'kind':kind,'value':value,'unsupported':False}


def number_species(question):
    intent=catalog_intent(question)
    if intent and intent[0]=='number':
        n=intent[1]
        return next((slug for slug,s in raw_data()['species'].items() if s['id']==n),None)
    return None


def simple_metadata_answer(question, species):
    """Only narrow, exact questions; don't pretend PokéAPI stores ability effects."""
    if not species or re.search(r'설명|효과|어떻게|원리|차이|비교|전용|기술|진화|배우|Z',question,re.I):return None
    if not re.search(r'타입|특성|도감\s*번호|몇\s*번|첫\s*등장|몇\s*세대',question):return None
    from pokemon_intents import question_species, FORM_LABELS, ABILITY_KO
    if len(question_species(question))>1:return None
    data=raw_data(); names=load_names()
    forms=[p for p in data['pokemon'] if p['species_name']==species]
    if not forms:return None
    requested=[]
    for p in forms:
        if FORM_LABELS.get(p['name'],'') and FORM_LABELS[p['name']] in question:requested.append(p)
    for region, suffix in REGIONS.items():
        if region in question:
            requested.extend(p for p in forms if p['name'].endswith('-'+suffix))
    if re.search(r'메가|거다이맥스',question):return None
    if not requested:
        # Avoid silently answering base-form data for a vaguely described form.
        if re.search(r'모습|폼|스타일|리전',question):return None
        requested=[next((p for p in forms if p['is_default']),forms[0])]
    p=requested[0]; label=names.get(species,species)
    if p['name']!=species and not p['is_default']:
        label=FORM_LABELS.get(p['name'], f'{next((r for r,s in REGIONS.items() if p["name"].endswith("-"+s)), "")} {label}'.strip())
    lines=[]
    if '타입' in question:lines.append('타입: '+', '.join(TYPE_KO.get(t['name'],t['name']) for t in p['types']))
    if '특성' in question:
        from pokemon_dex_v15 import ability_label
        abilities=', '.join(ability_label(a['name']) + (' (숨겨진 특성)' if a.get('is_hidden') else '') for a in p['abilities'])
        lines.append('특성: '+abilities)
    if re.search(r'도감\s*번호|몇\s*번',question) and not re.search(r'세대',question):lines.append(f'전국도감 번호: {data["species"][species]["id"]}')
    if re.search(r'첫\s*등장|몇\s*세대',question) and re.search(r'세대',question):
        gen = GENERATIONS.get(data['species'][species].get('generation','').replace('generation-',''))
        if gen: lines.append(f'첫 등장 세대: {gen}세대')
    if not lines:return None
    evidence=[{'id':'M1','source':'PokéAPI','title':label,'url':p['api_url'],'content':str(p)}]
    return '**'+label+'**의 정보입니다.\n\n'+'\n\n'.join('- '+line+' [M1]' for line in lines), evidence
