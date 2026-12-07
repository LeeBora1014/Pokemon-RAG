"""Deterministic, source-linked mechanics for capabilities and exclusive Z-moves."""
import re
from pokemon_features import raw_data
from pokemon_korean_names import load_names


def special_mechanics_answer(question, species):
    if not species: return None
    data=raw_data()
    names=load_names()
    label=names.get(species,species)
    if re.search(r'거다이맥스|gigantamax|gmax',question,re.I) and re.search(r'할 수|가능|있어|있나요|있니|존재|되나|되나요|여부|형태|모습',question):
        forms=[p for p in data['pokemon'] if p['species_name']==species and p['name'].endswith('-gmax')]
        if forms:
            form=forms[0]
            answer=f'**{label}**는 **거다이맥스가 가능합니다.** 거다이맥스 형태 **{form["name"]}**가 PokéAPI에 등록되어 있습니다. [M1]\n\n*실제 배틀에서 거다이맥스하려면 게임별 조건을 충족해야 합니다.*'
            evidence=[{'id':'M1','source':'PokéAPI','title':f'{label} 거다이맥스 형태','url':form['api_url'],'content':str(form)}]
            return answer,evidence
        return (f'수집된 PokéAPI 메타데이터에서는 **{label}**의 거다이맥스 형태를 확인하지 못했습니다. 이는 모든 게임에서 불가능하다는 단정은 아닙니다.',[])
    if species=='eevee' and re.search(r'전용\s*Z\s*기술|이브이\s*Z|나인이볼부스트',question,re.I):
        return ('**이브이**의 전용 Z기술은 <strong>나인이볼부스트(Extreme Evoboost)</strong>입니다. [W1]\n\n'
                '이브이Z를 지닌 이브이가 <strong>뒀다쓰기(Last Resort)</strong>를 바탕으로 사용할 수 있으며, '
                '자신의 공격·방어·특수공격·특수방어·스피드를 각각 2랭크 올립니다. [W1]',
                [{'id':'W1','source':'로컬 게임 기술 정보 요약 (외부 원문 미검증)','title':'이브이Z','url':'https://pokemon.fandom.com/ko/wiki/이브이Z',
                  'content':'이브이의 전용 Z기술 나인이볼부스트(Extreme Evoboost). 이브이Z와 뒀다쓰기를 사용하며 공격, 방어, 특수공격, 특수방어, 스피드 각각 2랭크 상승.'}])
    return None
