"""Conservative, auditable Korean ability facts (game mechanics only).
No wiki/film/anime citations are used for these curated descriptions.
"""
import re
from pokemon_ability_effects_v21 import get_effect
from pokemon_ability_effects_v22 import wiki_ability_effect
from pokemon_features import raw_data
from pokemon_korean_names import load_names

ABILITY_NAMES = {
 'unseen-fist':'보이지 않는 주먹','run-away':'도주','pastel-veil':'파스텔베일','anticipation':'위험예지',
 'frisk':'통찰','harvest':'수확',
 'poison-touch':'독수','gluttony':'먹보','power-of-alchemy':'과학의힘',
 'illusion':'일루전','immunity':'면역','thick-fat':'두꺼운지방',
 'overgrow':'심록','chlorophyll':'엽록소','strong-jaw':'옹골찬턱',
 'shell-armor':'조가비갑옷','swift-swim':'쓱쓱',
 'pressure':'프레셔','levitate':'부유','static':'정전기',
 'lightning-rod':'피뢰침','protean':'변환자재','torrent':'급류',
 'overcoat':'방진','intimidate':'위협','inner-focus':'정신력',
 'sturdy':'옹골참','adaptability':'적응력','technician':'테크니션',
 'synchronize':'싱크로','trace':'트레이스','limber':'유연',
 'mold-breaker':'틀깨기','prankster':'짓궂은마음','moxie':'자기과신',
}
ABILITY_EFFECTS = {
 'immunity':'독 상태가 되지 않습니다.',
 'thick-fat':'불꽃 타입과 얼음 타입 기술로 받는 피해가 절반이 됩니다.',
 'gluttony':'통상 HP가 1/4 이하일 때 사용하는 나무열매를 HP가 1/2 이하일 때 사용합니다.',
 'illusion':'배틀에 나올 때 파티의 마지막 포켓몬 모습으로 보입니다. 직접 공격 기술로 피해를 받으면 모습이 해제됩니다. 실제 타입이나 기술은 바뀌지 않습니다.',
 'overgrow':'HP가 최대 HP의 1/3 이하일 때 풀 타입 기술의 위력이 1.5배가 됩니다.',
 'chlorophyll':'햇살이 강한 상태에서 스피드가 2배가 됩니다.',
 'run-away':'야생 포켓몬과의 배틀에서 도망칠 수 있습니다.',
 'pastel-veil':'자신과 아군이 독 상태가 되는 것을 막습니다.',
 'anticipation':'상대가 자신에게 효과가 굉장한 기술이나 일격필살기를 가지고 있으면 등장 시 이를 감지합니다.',
 'poison-touch':'접촉하는 공격 기술을 맞힌 상대를 일정 확률로 독 상태로 만듭니다.',
 'power-of-alchemy':'아군이 쓰러지면 그 아군의 특성을 이어받습니다.',
 'torrent':'HP가 최대 HP의 1/3 이하일 때 물 타입 기술의 위력이 1.5배가 됩니다.',
 'moxie':'자신의 공격으로 상대 포켓몬을 쓰러뜨리면 공격이 1랭크 상승합니다.',
}

def ability_name(slug):
    from pokemon_abilities_ko_v19 import korean_ability
    return korean_ability(slug)  # Unknowns are NOT shown as English slugs.

def _evidence(slug, info=None):
    # The official ability API is an appropriate source for game-effect semantics.
    info = info or get_effect(slug, ABILITY_EFFECTS)
    return {'id':'W1','source':info.get('source') or '로컬 게임 특성 설명', 'title':ability_name(slug) or '특성',
            'url':info.get('url') or f'https://pokeapi.co/api/v2/ability/{slug}/',
            'content':info.get('text','')}

def _resolved_effect(slug):
    info = get_effect(slug, ABILITY_EFFECTS)
    if info.get("text"):
        return info
    ko = ability_name(slug)
    try:
        return wiki_ability_effect(ko) or {"text":"", "source":""}
    except (ImportError, OSError):
        return {"text":"", "source":""}

def ability_effect_answer(question, species=None):
    if not re.search(r'특성|효과|설명|작동|심록|엽록소',question):
        return None
    if not re.search(r'설명|효과|작동|어떻게|무슨|뭐야|알려',question):
        return None
    # Match all explicitly named abilities (including names loaded from PokéAPI).
    # Avoid treating a species-name question as a request about a substring.
    all_slugs = {a['name'] for p in raw_data()['pokemon'] for a in p['abilities']}
    from pokemon_abilities_ko_v19 import korean_ability
    aliases = [(korean_ability(slug, allow_network=False), slug) for slug in all_slugs]
    aliases = [(name, slug) for name, slug in aliases if name and name in question]
    aliases.sort(key=lambda pair: -len(pair[0]))
    matched = []
    occupied = []
    for name, slug in aliases:
        for occurrence in re.finditer(re.escape(name), question):
            span = occurrence.span()
            if not any(span[0] >= left and span[1] <= right for left, right in occupied):
                matched.append(slug)
                occupied.append(span)
                break
    # Explicit effect queries have precedence over the selected sidebar species.
    # If no particular ability is named, fall through to that Pokémon's abilities.
    if matched and not re.search(r'의\s*특성', question):
        lines = []
        sources = []
        for slug in matched:
            ko = ability_name(slug) or slug
            info = _resolved_effect(slug)
            if info.get('text'):
                idx = len(sources) + 1
                lines.append(f'**{ko}**: {info["text"]} [W{idx}]')
                sources.append(dict(_evidence(slug, info), id=f'W{idx}'))
            else:
                lines.append(f'**{ko}**: 현재 확인 가능한 한국어 게임 효과 설명이 없습니다.')
        return '\n\n'.join(lines), sources
    if not species or species not in raw_data()['species']:
        return None
    forms=[p for p in raw_data()['pokemon'] if p['species_name']==species]
    p=next((x for x in forms if x.get('is_default')),forms[0] if forms else None)
    if not p:return None
    names=load_names(); lines=[f'**{names.get(species,species)}**의 특성입니다.']; sources=[]
    for a in p['abilities']:
        slug=a['name']; ko=ability_name(slug)
        label=ko or '한국어 명칭 확인 필요'
        hidden=' (숨겨진 특성)' if a.get('is_hidden') else ''
        info=_resolved_effect(slug)
        if info['text']:
            # Distinct ability citations point to the matching ability endpoint.
            idx=len(sources)+1
            lines.append(f'- **{label}**{hidden}: {info["text"]} [W{idx}]')
            sources.append(dict(_evidence(slug, info),id=f'W{idx}'))
        else:
            lines.append(f'- **{label}**{hidden}: 한국어로 확인된 효과 설명이 없습니다.')
    return '\n'.join(lines),sources
