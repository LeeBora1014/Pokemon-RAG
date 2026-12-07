"""Natural-language metadata filters, with explicit AND/OR/exclusion/equality.
Conservative parser: unknown constraints return unsupported rather than false matches.
"""
import re
from pokemon_features import raw_data, TYPE_KO, ABILITY_KO, STAT_KO
from pokemon_korean_names import load_names

TYPE_ALIASES = {v:k for k,v in TYPE_KO.items()}
TYPE_ALIASES.update({'불':'fire','격투':'fighting','에스퍼':'psychic'})

NUMERIC_FIELDS = [(r'몸무게|무게|체중','weight_hg',{'kg':10,'킬로그램':10,'g':.01,'그램':.01}),
                  (r'키|신장|높이','height_dm',{'cm':.1,'센티미터':.1,'m':10,'미터':10})]
for ko,en in STAT_KO.items():NUMERIC_FIELDS.append((re.escape(ko),'stat:'+en,{'':1}))

def _numeric(part):
    out=[]
    for label,field,units in NUMERIC_FIELDS:
        units_pat='|'.join(re.escape(u) for u in sorted((u for u in units if u),key=len,reverse=True))
        pattern=r'(?<![가-힣a-zA-Z])(?:'+label+r')\s*(?:가|이|은|는|도)?\s*(?:최대|최소|정확히)?\s*(\d+(?:\.\d+)?)\s*('+units_pat+r')?\s*(이상|이하|초과|미만|이거나|이고|인|이|거나|이고|이며|인\s*포켓몬|$)'
        for m in re.finditer(pattern,part,re.I):
            unit=(m.group(2) or '').lower()
            if field in ('weight_hg','height_dm') and not unit:continue
            following=part[m.end(2):m.end()+15] if m.lastindex and m.group(2) else part[m.end(1):m.end()+15]
            tail=m.group(3) or ''
            pre=part[max(0,m.start()-5):m.start()]
            if tail.startswith('이상') or '최소' in pre:op='>='
            elif tail.startswith('이하') or '최대' in pre:op='<='
            elif tail.startswith('초과'):op='>'
            elif tail.startswith('미만'):op='<'
            else:op='=='
            out.append({'field':field,'op':op,'value':float(m.group(1))*units[unit],'display':m.group(0)})
    return out

def _types(text):
    found=[]
    # Explicit type words or grouped forms '불, 비행 타입'.
    for m in re.finditer(r'(?:불꽃|에스퍼|노말|전기|비행|강철|고스트|드래곤|페어리|격투|바위|얼음|벌레|독|땅|풀|물|악|불)(?:\s*[,·/]\s*(?:불꽃|에스퍼|노말|전기|비행|강철|고스트|드래곤|페어리|격투|바위|얼음|벌레|독|땅|풀|물|악|불))*\s*타입',text):
        for label in re.findall(r'불꽃|에스퍼|노말|전기|비행|강철|고스트|드래곤|페어리|격투|바위|얼음|벌레|독|땅|풀|물|악|불',m.group()):
            if TYPE_ALIASES[label] not in found:found.append(TYPE_ALIASES[label])
    return found

def _parse_branch(text):
    # Remove exclusions before reading positives.
    exclusion=[]
    for m in re.finditer(r'((?:(?:[가-힣]+)\s*[,·/]\s*)*[가-힣]+\s*타입)\s*(?:을|를|은|는)?\s*(?:제외|빼고|아닌|않는)',text):
        exclusion.extend(_types(m.group(1)))
    clean=re.sub(r'((?:(?:[가-힣]+)\s*[,·/]\s*)*[가-힣]+\s*타입)\s*(?:을|를|은|는)?\s*(?:제외|빼고|아닌|않는)',' ',text)
    if re.search(r'제외|빼고|아닌|않는',clean):return None
    types=_types(clean)
    abilities=[a for a,ko in ABILITY_KO.items() if re.search(re.escape(ko)+r'\s*특성',clean)]
    nums=_numeric(clean)
    # Do not silently discard malformed numeric conditions.
    if re.search(r'몸무게|무게|체중|키가|키는|신장',clean) and not nums:return None
    if not(types or abilities or nums or exclusion):return None
    return types,abilities,nums,exclusion

def conditional_search(question,limit=None):
    # Explicitly excluded named species are a global filter, not a request to select that species.
    from pokemon_intents import question_species
    exclusions = set()
    clean_question = question
    for slug in question_species(question):
        from pokemon_intents import SPECIES_HINTS
        label = next((k for k,v in SPECIES_HINTS.items() if v==slug and k in question), load_names().get(slug, slug))
        for alias in sorted({label, slug}, key=len, reverse=True):
            if not alias: continue
            match = re.search(re.escape(alias) + r'\s*(?:의\s*진화\s*(?:라인|계열|트리|경로)\s*)?(?:을|를|은|는)?\s*(?:제외한|제외하고|제외|빼고|아닌)', clean_question, re.I)
            if match:
                exclusions.add(slug)
                clean_question = clean_question[:match.start()] + ' ' + clean_question[match.end():]
                clean_question = re.sub(r'진화\s*(?:라인|계열|트리|경로)\s*(?:을|를)?', ' ', clean_question)
                break
    # "진화 라인을 제외" means exclude every species in that evolution chain.
    if exclusions and re.search(r'진화\s*(?:라인|계열|트리|경로)', question):
        from pokemon_features import evolution_line
        exclusions = set().union(*(set(evolution_line(s)) for s in exclusions))
    branches=re.split(r'\s*(?:이거나|또는|\bOR\b)\s*',clean_question,flags=re.I)
    # Split only outside numeric phrases: '100kg이거나' still separates correctly.
    parsed=[_parse_branch(p) for p in branches]
    if any(p is None for p in parsed):return [],{'unsupported':True}
    names=load_names(); result=[]
    for item in raw_data()['pokemon']:
        if not item['is_default'] or item['species_name'] in exclusions:continue
        itypes={x['name'] for x in item['types']}; iabilities={x['name'] for x in item['abilities']}
        for types,abilities,nums,exclude in parsed:
            if any(x in itypes for x in exclude):continue
            if not set(types).issubset(itypes) or not set(abilities).issubset(iabilities):continue
            valid=True
            for num in nums:
                field=num['field']; v=item['stats'].get(field[5:]) if field.startswith('stat:') else item.get(field)
                if v is None or not {'>=':v>=num['value'],'<=':v<=num['value'],'>':v>num['value'],'<':v<num['value'],'==':v==num['value']}[num['op']]:
                    valid=False;break
            if valid:
                result.append({'name':item['name'],'species':item['species_name'],
                 'label':names.get(item['species_name'],item['name']), 'url':item['api_url'],
                 'weight_kg':item['weight_hg']/10,'height_m':item['height_dm']/10,
                 'types':list(itypes),'abilities':list(iabilities)})
                break
    result.sort(key=lambda x:x['label'])
    return (result if limit is None else result[:limit]), {'unsupported':False,'composite':len(parsed)>1,'types':['조건 검색'],'abilities':[],'numerics':[]}

def is_discovery_question(question):
    if not re.search(r'포켓몬|찾아|검색|목록|보여|알려|추천|누가|어떤',question):return False
    return bool(re.search(r'타입|특성|몸무게|무게|체중|키가|키는|신장|높이|스피드|특공|방어',question))


def has_named_exclusion(question):
    from pokemon_intents import question_species
    names = load_names()
    from pokemon_intents import SPECIES_HINTS
    return any(re.search(re.escape(alias)+r'\s*(?:의\s*진화\s*(?:라인|계열|트리|경로)\s*)?(?:을|를|은|는)?\s*(?:제외한|제외하고|제외|빼고|아닌)',question,re.I)
               for slug in question_species(question) for alias in (names.get(slug,slug),slug,*(k for k,v in SPECIES_HINTS.items() if v==slug)) if alias)
