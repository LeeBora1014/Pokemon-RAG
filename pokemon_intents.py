"""Metadata-only question routing and form facts; no new embeddings needed."""
import re
from pokemon_features import mentioned_species, raw_data, TYPE_KO
from pokemon_korean_names import load_names

ABILITY_KO = {'anticipation':'위험예지','overcoat':'방진','protean':'변환자재','torrent':'급류','static':'정전기','lightning-rod':'피뢰침','levitate':'부유','pressure':'프레셔','illusion':'일루전'}
FORM_LABELS = {
 'wormadam-plant':'초목도롱','wormadam-sandy':'모래땅도롱','wormadam-trash':'슈레도롱',
 'oricorio-baile':'이글이글 스타일','oricorio-pom-pom':'파칙파칙 스타일',
 'oricorio-pau':'훌라훌라 스타일','oricorio-sensu':'하늘하늘 스타일',
 'giratina-altered':'어나더폼','giratina-origin':'오리진폼',
 'deoxys-normal':'노말폼','deoxys-attack':'어택폼','deoxys-defense':'디펜스폼','deoxys-speed':'스피드폼',
 'darmanitan-standard':'일반 모습','darmanitan-zen':'달마모드',
 'zoroark-hisui':'히스이 조로아크',
}
SPECIES_HINTS = {'도롱마담':'wormadam','춤추새':'oricorio','히스이 조로아크':'zoroark', '조로아크':'zoroark','조로아':'zorua','웨이니발':'quaquaval', '카포에라':'hitmontop','나시':'exeggutor','아라리':'exeggcute','이브이':'eevee','이상해씨':'bulbasaur'}

def question_species(question):
    """Resolve explicit species mentions, including named forms, independently of sidebar state."""
    candidates=[]
    for name,slug in SPECIES_HINTS.items():
        if name in question and not (name == '조로아' and '조로아크' in question):
            candidates.append((question.find(name),-len(name),slug))
    for form,label in FORM_LABELS.items():
        if label in question:
            candidates.append((question.find(label),-len(label),next((p['species_name'] for p in raw_data()['pokemon'] if p['name']==form),form.split('-')[0])))
    for species in mentioned_species(question):
        # A shorter species name embedded in a longer one is not another target.
        # e.g. 조로아 in 조로아크.
        if any(slug != species and name in question and any(
                short in name for short in (load_names().get(species, ''), species) if short
        ) for name, slug in SPECIES_HINTS.items()):
            continue
        names=load_names()
        aliases=[species,names.get(species,'')]
        offsets=[question.lower().find(a.lower()) for a in aliases if a and a.lower() in question.lower()]
        if offsets: candidates.append((min(offsets),-len(species),species))
    ordered=[]
    for _,_,slug in sorted(candidates):
        if slug not in ordered:ordered.append(slug)
    return ordered

def target_species(question):
    found=question_species(question)
    return found[0] if found else None

def is_global_discovery(question):
    """Species form questions are not global searches, even when they say '타입인 형태'."""
    from pokemon_features import is_discovery_question
    if question_species(question):return False
    return is_discovery_question(question)

def _particle(word, consonant, vowel):
    # Hangul syllable jongseong: 0 means no final consonant.
    code=ord(word[-1]) if word else 0
    return consonant if 0xAC00<=code<=0xD7A3 and (code-0xAC00)%28 else vowel

def form_fact_answer(question, species):
    """Answer single form, type->form, or full form comparison with PokéAPI evidence."""
    if not species or not re.search(r'타입|특성',question):return None
    if len(question_species(question))>1 or re.search(r'비교|차이|대결',question) and len(question_species(question))>1:return None
    # Explicit regional and mega forms use existing validated RAG path.
    if re.search(r'메가|거다이맥스',question,re.I):return None
    if re.search(r'알로라|가라르|히스이|팔데아',question,re.I):
        from pokemon_catalog import simple_metadata_answer
        return simple_metadata_answer(question,species)
    forms=[p for p in raw_data()['pokemon'] if p['species_name']==species]
    if len(forms)<2:return None
    if '타입' in question and '특성' in question and not any(label in question for label in FORM_LABELS.values()) and not re.search(r'알로라|가라르|히스이|팔데아',question):return None
    wants_types='타입' in question
    def value(p):
        from pokemon_dex_v15 import ability_label
        return tuple(TYPE_KO.get(t['name'],t['name']) for t in p['types']) if wants_types else tuple(ability_label(a['name']) for a in p['abilities'])
    if len({value(p) for p in forms})<=1:return None
    species_label=load_names().get(species,{'wormadam':'도롱마담','oricorio':'춤추새'}.get(species,species))
    explicit=[p for p in forms if (label:=FORM_LABELS.get(p['name'])) and label in question]
    if explicit:
        forms=explicit[:1]
        mode='explicit'
    else:
        # Reverse lookup only when question asks WHICH form has specified types.
        reverse=bool(wants_types and re.search(r'어떤|무슨|어느|뭐|무엇',question) and re.search(r'폼|모습|형태|스타일',question))
        if reverse:
            requested=[ko for en,ko in TYPE_KO.items() if re.search(re.escape(ko)+r'\s*(?:타입|[,/·]|과|와|이고|이면서|인|$)',question)]
            # '벌레, 땅 타입' captures both; only exact dual-type match is accepted.
            if requested:
                matched=[p for p in forms if set(value(p))==set(requested)]
                if matched:
                    forms=matched
                    mode='reverse'
                else:
                    return (f'{species_label}의 모습 중 요청한 타입 조합과 일치하는 형태를 확인하지 못했습니다.',[])
            else:mode='all'
        else:mode='all'
    distinct=[];seen=set()
    for p in forms:
        val=value(p)
        if val not in seen:distinct.append(p);seen.add(val)
    if mode=='explicit':
        heading=f'**{species_label}**의 요청한 모습 정보입니다.'
    elif mode=='reverse':
        heading=f'**{species_label}**의 모습 중 요청한 타입 조합과 일치하는 형태입니다.'
    else:
        heading=f'**{species_label}**{_particle(species_label,"은","는")} 모습에 따라 {"타입" if wants_types else "특성"}이 다릅니다.'
    lines=[heading];evidence=[]
    for p in distinct[:15]:
        idx=len(evidence)+1
        label=FORM_LABELS.get(p['name'],p['name'].removeprefix(species+'-'))
        lines.append(f'- **{label}**: {", ".join(value(p))} [M{idx}]')
        evidence.append({'id':f'M{idx}','source':'PokéAPI','title':f'{species_label} · {label}', 'url':p['api_url'],'content':str(p)})
    return '\n'.join(lines),evidence


def form_overview_answer(question, species):
    """List known distinct regional forms from collected metadata, without wiki scraping."""
    if not species or not re.search(r'다른\s*모습|다른\s*폼|리전폼|리전\s*폼|모습\s*종류',question):return None
    if re.search(r'기술|효과|진화',question):return None
    forms=[p for p in raw_data()['pokemon'] if p['species_name']==species]
    if len(forms)<2:return None
    names=load_names(); label=names.get(species,species); evidence=[];lines=[f'**{label}**의 수집된 모습 정보입니다.']
    for p in forms:
        idx=len(evidence)+1
        form_label=FORM_LABELS.get(p['name'])
        if not form_label:
            region=next((k for k,v in [('알로라','alola'),('가라르','galar'),('히스이','hisui'),('팔데아','paldea')] if p['name'].endswith('-'+v)),None)
            form_label=(region+' '+label) if region else (label if p['is_default'] else p['name'])
        types=', '.join(TYPE_KO.get(t['name'],t['name']) for t in p['types'])
        from pokemon_dex_v15 import ability_label
        ability=', '.join(ability_label(a['name']) for a in p['abilities'])
        lines.append(f'- **{form_label}**: 타입 {types} · 특성 {ability} [M{idx}]')
        evidence.append({'id':f'M{idx}','source':'PokéAPI','title':form_label,'url':p['api_url'],'content':str(p)})
    return '\n'.join(lines),evidence
