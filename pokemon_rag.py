"""기능: 근거 병합, LangGraph 검색/생성, 출처 표시."""
import os
import re
import time
from collections import defaultdict
from typing import TypedDict

from dotenv import load_dotenv
from langgraph.graph import StateGraph, START, END
from pokemon_index_text import load_and_build, POKEMON_KO
from pokemon_topics import classify_topic, expanded_queries, validate_citations
from pokemon_features import mentioned_species, is_capability_question, evolution_guide, evolution_line, mega_forms
from pokemon_korean_names import load_names, display_name
from pokemon_vector_store import build_vector_store, matching_named_records, search_pokemon, requests_specific_form
from pokemon_mmr_v17 import mmr_select
from pokemon_verification_v17 import verify_answer
from pokemon_vector_store import get_embeddings
from pokemon_external_docs import (llm, extract_search_terms, search_wiki,
                                   fetch_wiki_pages, select_relevant_pages, index_wiki_pages)

load_dotenv()


class RagState(TypedDict, total=False):
    question: str
    selected_species: str
    records: list
    metadata_store: object
    evidence: list
    selected_names: list
    selected_ids: list
    warning: str
    answer: str
    verification: dict
    search_comparison: dict


def ability_ids(selected):
    """선택된 기능 텍스트에 들어 있는 PokéAPI 특성 식별자만 추출한다."""
    values = []
    for record in selected:
        match = re.search(r"^특성:\s*(.+)$", record.get('text', ''), re.MULTILINE)
        if not match:
            continue
        for slug in re.findall(r"[a-z]+(?:-[a-z]+)*", match.group(1).lower()):
            if slug not in ('hidden',):
                values.append(slug)
    return list(dict.fromkeys(values))


def retrieve(state: RagState):
    t0 = time.perf_counter()
    question, records, store = state['question'], state['records'], state['metadata_store']
    top_k = max(1, int(os.getenv('SEARCH_TOP_K', '3')))
    selected, explicit = matching_named_records(question, records)
    context_species = state.get('selected_species')
    if context_species and not mentioned_species(question):
        # Keep the selected Pokémon when a question omits its name.
        selected, explicit = matching_named_records(context_species + ' ' + question, records)
    # A question about whether an evolution *can* Mega Evolve is not a request
    # for a fictional Mega form of the currently selected Pokémon.
    if is_capability_question(question):
        explicit = False
        targets = mentioned_species(question) or ([context_species] if context_species else [])
        expanded = []
        by_name = {r['name']: r for r in records}
        for target in targets:
            for species in evolution_line(target):
                for rec in records:
                    if rec['metadata'].get('species_name') == species and (rec['name'] == species or rec['name'] in __import__('pokemon_korean_names').default_form_names() or '-mega' in rec['name']):
                        if rec['id'] not in {x['id'] for x in expanded}:
                            expanded.append(rec)
        if expanded:
            selected = expanded
    elif context_species and not selected and not explicit:
        selected, explicit = matching_named_records(context_species, records)
    # 폼을 명시했지만 해당 형태가 기능 메타데이터에 없으면 즉시 종료한다.
    # 벡터 검색은 이름/형태의 존재 여부를 검증하는 수단이 아니다.
    if explicit and not selected:
        notice = ('요청한 특수 폼을 현재 색인 데이터에서 확인할 수 없습니다. '
                  '다른 포켓몬이나 일반형의 정보로 대체하지 않습니다.')
        print(f'[기능] 특수 폼 검증 실패: {question!r} / 외부 검색 및 답변 생성 차단')
        return {'evidence': [], 'selected_names': [], 'selected_ids': [],
                'warning': notice}
    # Pin selected IDs from structured resolution, not from a second semantic name lookup.
    from langchain_core.documents import Document
    metadata_results = []
    for rec in selected[:max(top_k, len(selected) if is_capability_question(question) else top_k)]:
        raw = store._collection.get(ids=[rec['id']], include=['documents', 'metadatas'])
        if raw['ids']:
            metadata_results.append((Document(page_content=raw['documents'][0], metadata=raw['metadatas'][0]), None))
    notice = None
    if not metadata_results and not explicit:
        metadata_results, notice = search_pokemon(store, question, records, top_k=top_k)
    # 존재하는 형태라도 DB에서 해당 ID를 읽지 못하면 위키만으로 답하지 않는다.
    if explicit and (not metadata_results or len(metadata_results) != len(selected[:top_k])):
        notice = '요청한 특수 폼의 메타데이터를 DB에서 확인하지 못했습니다. 답변을 생성하지 않습니다.'
        print(f'[기능] 특수 폼 메타데이터 조회 실패: {question!r}')
        return {'evidence': [], 'selected_names': [], 'selected_ids': [],
                'warning': notice}
    evidence = []
    comparison = {}
    for doc, _ in metadata_results:
        evidence.append({'id': f'M{len(evidence)+1}', 'source': 'PokéAPI',
                         'url': doc.metadata.get('source_url', ''),
                         'title': doc.metadata.get('name', ''), 'content': doc.page_content})
    if is_capability_question(question):
        targets = mentioned_species(question) or ([context_species] if context_species else [])
        for target in targets[:2]:
            guide = evolution_guide(target, records)
            if not guide:
                continue
            existing = {e['url'] for e in evidence}
            for item in guide['evidence']:
                if item['url'] in existing:
                    continue
                evidence.append(dict(item, id=f'M{sum(e["id"].startswith("M") for e in evidence)+1}'))
                existing.add(item['url'])
        return {'evidence': evidence, 'selected_names': [r['name'] for r in selected],
                'selected_ids': [r['id'] for r in selected], 'warning': ''}
    selected_names = [r['name'] for r in selected]
    selected_ids = [r['id'] for r in selected]
    ko_names = load_names()
    aliases = list(dict.fromkeys(ko_names.get(r['metadata'].get('species_name', ''), r['name']) for r in selected))
    topic = classify_topic(question)
    # When the user asks about forms, keep all known forms in the structured evidence.
    if topic == 'forms':
        family_slugs = {r['metadata'].get('species_name') for r in selected}
        known_forms = [r for r in records if r['metadata'].get('species_name') in family_slugs]
        for rec in known_forms[:30]:
            if rec['id'] not in selected_ids:
                evidence.append({'id': f'M{sum(e["id"].startswith("M") for e in evidence)+1}',
                                 'source': 'PokéAPI', 'url': rec['metadata'].get('source_url',''),
                                 'title': rec['name'], 'content': rec['text']})
                selected_ids.append(rec['id'])
    abilities = ability_ids(selected)
    try:
        terms = extract_search_terms(question, aliases or selected_names)
        print(f'[PERF] 검색어 추출: {time.perf_counter()-t0:.1f}초')
        # 능력치 원문에 있는 영문 식별자를 보조 검색어로 사용한다. 번역어를 추측하지 않는다.
        ability_terms = [f'{a.replace("-", " ")} 특성' for a in abilities]
        queries = list(dict.fromkeys([*expanded_queries(question, aliases), *terms, *ability_terms]))
        print(f'[기능] 실제 검색어: {queries}')
        print(f'[기능] 특성명 검증 대상: {abilities}')
        candidates = search_wiki(queries, limit=int(os.getenv('WIKI_RESULTS_PER_TERM', '3')))
        print(f'[PERF] 위키 검색 완료: {time.perf_counter()-t0:.1f}초')
        pages = fetch_wiki_pages(candidates)
        # Film/anime character pages are not reliable sources for game mechanics.
        if re.search(r'특성|타입|세대|진화', question) and not re.search(r'애니|영화|극장판|설정', question):
            pages = [p for p in pages if not re.search(r'\(M\d+\)|\(애니메이션\)|\(극장판\)', p.get('title',''), re.I)]
        chosen = select_relevant_pages(question + ' 특성 ' + ', '.join(abilities), pages, aliases or selected_names)
        print(f'[PERF] 위키 수집/선별 완료: {time.perf_counter()-t0:.1f}초')
        if not candidates:
            print('[기능] 검색 후보 0건: API 응답과 검색어를 확인하세요.')
        elif not pages:
            print('[기능] 본문 0건: API 본문 추출을 확인하세요.')
        elif not chosen:
            print('[기능] 선별 0건: 관련성 판정에서 모두 제외됐습니다.')
        if chosen:
            docs_store, added = index_wiki_pages(chosen, selected_ids)
            print(f'[기능] 포켓몬 위키 문서 {len(chosen)}개, 신규 청크 {added}개')
            limit = max(1, int(os.getenv('DOCUMENT_TOP_K', '4')))
            search_queries = list(dict.fromkeys([*expanded_queries(question, aliases), *ability_terms]))
            allowed = {p['url'] for p in chosen}
            scores = {}
            for q in search_queries:
                for doc, distance in docs_store.similarity_search_with_score(q, k=limit):
                    url = doc.metadata.get('source_url', '')
                    if url not in allowed:
                        continue
                    chunk_id = doc.metadata.get('item_id', '')
                    if not chunk_id:
                        continue
                    if chunk_id not in scores or distance < scores[chunk_id][0]:
                        scores[chunk_id] = (distance, doc)
            # 질문에 필요한 단어가 있는 청크를 가산점 처리. 원래 벡터 거리도 보존한다.
            ranked = []
            for distance, doc in scores.values():
                body = doc.page_content.lower()
                bonus = sum(0.18 for slug in abilities if slug in body or slug.replace('-', ' ') in body)
                ranked.append((distance - bonus, distance, doc))
            ranked.sort(key=lambda x: (x[0], x[1]))
            # 기능: 유사도 상위 후보(최대 30개)와 MMR 선택 결과 비교.
            candidate_docs = [(distance, doc) for _, distance, doc in ranked[:30]]
            baseline = []
            counts_baseline = defaultdict(int)
            for distance, doc in candidate_docs:
                url = doc.metadata.get('source_url','')
                if counts_baseline[url] >= 2: continue
                baseline.append((distance, doc)); counts_baseline[url] += 1
                if len(baseline) >= limit: break
            try:
                chosen_docs = mmr_select(candidate_docs, question, get_embeddings(), limit=limit,
                                         diversity=float(os.getenv('MMR_DIVERSITY','0.35')))
            except Exception as exc:
                print('[기능] MMR 실패, 유사도 검색으로 대체:', type(exc).__name__)
                chosen_docs = baseline
            comparison = {
                'similarity': [f"{d.metadata.get('title','')} · 청크 {d.metadata.get('item_id','')}" for _,d in baseline],
                'mmr': [f"{d.metadata.get('title','')} · 청크 {d.metadata.get('item_id','')}" for _,d in chosen_docs],
                'candidate_count':len(candidate_docs),
            }
            used_urls = set()
            used_chunks = set()
            for distance, doc in chosen_docs:
                url = doc.metadata.get('source_url', '')
                chunk_key = doc.metadata.get('item_id')
                if chunk_key in used_chunks: continue
                used_chunks.add(chunk_key)
                used_urls.add(url)
                evidence.append({'id': f'W{len(used_chunks)}', 'source': '포켓몬 위키',
                                 'url': url, 'title': doc.metadata.get('title', ''),
                                 'content': doc.page_content})
                print(f'[기능] MMR 선택: {doc.metadata.get("title", "")} / 거리 {distance:.4f}')
            print(f'[기능] 위키 근거 채택 {len(used_chunks)}건 / 전체 근거 {len(evidence)}건 (상한 {limit}건)')
            if not used_urls:
                print('[기능] 선택된 문서에서 관련 청크를 찾지 못했습니다.')
        else:
            print('[기능] 외부 문서 근거 0건: 메타데이터만 사용합니다.')
        warning = ''
    except Exception as exc:
        warning = '외부 문서를 가져오지 못해 메타데이터를 기준으로 답변합니다.'
        print('[기능/기능 주의]', warning)
    print(f'[PERF] 근거 검색 전체: {time.perf_counter()-t0:.1f}초')
    return {'evidence': evidence, 'selected_names': selected_names,
            'selected_ids': selected_ids, 'warning': warning, 'search_comparison': comparison}


def generate(state: RagState):
    evidence = state.get('evidence', [])
    if not evidence:
        return {'answer': state.get('warning') or '확인 가능한 근거를 찾지 못했습니다. 요청한 포켓몬 또는 특수 폼을 다시 확인해 주세요.'}
    if is_capability_question(state['question']):
        targets = mentioned_species(state['question']) or ([state.get('selected_species')] if state.get('selected_species') else [])
        if targets:
            target = targets[0]
            guide = evolution_guide(target, state['records'])
            if guide:
                names = load_names()
                base = names.get(target, target)
                direct = mega_forms(target, state['records'])
                lines = []
                citation_ids = [e['id'] for e in evidence if e['source'] == 'PokéAPI']
                citation = f' [{citation_ids[0]}]' if citation_ids else ''
                if direct:
                    lines.append(f'**{base}**는 메가진화할 수 있습니다.{citation}')
                else:
                    lines.append(f'**{base}** 자체는 메가진화할 수 없습니다.{citation}')
                mega = guide['mega']
                if mega:
                    for stage, forms in mega:
                        if stage != target:
                            species_map = __import__('pokemon_features').raw_data()['species']
                            lineage = []
                            cursor = stage
                            while cursor and cursor not in lineage:
                                lineage.append(cursor)
                                cursor = species_map.get(cursor, {}).get('evolves_from_species')
                            chain = ' → '.join(names.get(s, s) for s in reversed(lineage))
                            lines.append(f'진화 계열은 **{chain}**이며, **{names.get(stage,stage)}** 단계에서 메가진화할 수 있습니다.{citation}')
                        lines.append('가능한 메가폼: ' + ', '.join(display_name(f, names) for f in forms) + citation)
                else:
                    lines.append('현재 수집된 메타데이터에서 이 진화 계열의 메가폼을 확인하지 못했습니다.' + citation)
                # Each cited PokéAPI source is actually included in the evidence list.
                source_ids = [e['id'] for e in evidence if e['source'] == 'PokéAPI']
                if source_ids:
                    lines.append('근거: ' + ' '.join(f'[{x}]' for x in source_ids))
                return {'answer': '\n\n'.join(lines)}
    t_gen = time.perf_counter()
    print(f'[기능] 답변 생성에 전달된 근거: {[e["id"] + "/" + e["source"] for e in evidence]}')
    blocks = '\n\n'.join(f'[{e["id"]}] 출처: {e["source"]} / {e["title"]}\n{e["content"][:1800]}' for e in evidence)
    topic = classify_topic(state['question'])
    prompt = ('''당신은 포켓몬 정보 RAG 답변기입니다. 반드시 한국어로 답하세요.
다음 검색 근거에 있는 사실만 사용하세요. 추측하거나 없는 사실을 만들어내지 마세요. 게임 내 특성 효과를 묻는 경우 애니메이션·영화·도감의 설정 묘사를 게임 특성의 효과로 혼동하지 마세요. 특성의 게임 내 효과를 직접 확인할 수 있는 근거가 없으면 효과는 확인되지 않는다고 답하세요.
포켓몬의 형태(X/Y 등)를 혼동하지 마세요. 질문이 여러 형태를 포함하면 각각 구분하세요.
최종 답변은 한국어 명칭만 사용하세요. 포켓몬 이름, 폼 이름, 타입, 특성 이름에 영어 원문이나 영어 식별자를 병기하지 마세요.
예를 들어 '메가리자몽 X (Mega Charizard X)'가 아니라 '메가리자몽 X'라고 쓰고, 'Tough Claws (단단한발톱)'이 아니라 '단단한발톱'이라고만 쓰세요.
한국어 위키 문서에서 영어 특성 식별자와 한국어 명칭의 대응을 직접 확인할 수 있을 때에만 한국어 명칭을 사용하세요. 한국어 이름이 문서에 나와도 대응 관계가 불명확하면 번역하지 마세요.
한국어 명칭이 검증되지 않은 경우 임의로 번역하지 말고, 해당 명칭은 '한국어 명칭 확인 불가'라고 표시하세요. 영어 원문을 최종 답변에 노출하지 마세요.
근거 인용 표기 [M1], [W1] 및 출처 URL은 원형대로 유지하세요.
각 사실 문장 또는 진화 관계 설명의 끝에는 반드시 해당 사실을 뒷받침하는 [M1], [W1] 같은 인용 번호를 넣으세요. 제공되지 않은 번호를 만들어내지 마세요. 진화 관계를 설명할 때는 진화 관계가 실제로 언급된 문서만 인용하세요.
메타데이터와 외부 문서가 충돌하면 타입/특성/능력치는 메타데이터를 우선하고 충돌을 설명하세요.
문서에서 찾지 못한 정보는 확인 불가라고 답하세요.
존재 여부를 묻는 질문에서는 검색된 문서에 없다는 사실만으로 '없다'고 단정하지 마세요. 명시적으로 존재하지 않는다는 근거가 없으면 '확인할 수 없습니다'라고 답하세요.
다른 모습과 전용 기술은 PokéAPI 기본형만으로 존재 여부를 단정하지 말고 관련 위키 근거를 함께 확인하세요.
''' + f'\n질문: {state["question"]}\n\n근거:\n{blocks}')
    try:
        answer = str(llm().invoke(prompt).content)
    except Exception as exc:
        answer = '답변 생성에 실패했습니다. 잠시 후 다시 시도해 주세요.'
    # 모델이 인용 번호를 누락한 경우, 동일한 근거를 사용해 인용만 재검토한다.
    # 추측으로 임의의 번호를 붙이지 않는다.
    if not re.search(r'\[(?:M|W)\d+\]', answer) and not answer.startswith('답변 생성에 실패'):
        try:
            valid = {e['id'] for e in evidence}
            revised = str(llm().invoke(
                '아래 답변의 사실 문장 끝에, 제시된 근거로 직접 뒷받침되는 인용 번호를 추가하세요. '
                '답변 내용은 바꾸지 마세요. 근거에 없는 사실은 인용하지 마세요. '
                '번호는 주어진 것만 사용하세요. 설명 없이 수정된 답변만 출력하세요.\n\n'
                f'답변:\n{answer}\n\n근거:\n{blocks}'
            ).content)
            cited = set(re.findall(r'\[((?:M|W)\d+)\]', revised))
            if cited and cited <= valid:
                answer = revised
            else:
                print('[기능] 인용 재검토 후에도 유효한 근거 번호를 확보하지 못했습니다.')
        except Exception as exc:
            print(f'[기능] 인용 재검토 실패: {type(exc).__name__}: {exc}')
    if not validate_citations(answer, evidence):
        answer = '답변에 유효하지 않은 출처 번호가 포함되어 결과를 확인할 수 없습니다. 다시 질문해 주세요.'
    print(f'[PERF] 답변 생성 전체: {time.perf_counter()-t_gen:.1f}초')
    return {'answer': answer}


def verify(state: RagState):
    answer, report = verify_answer(state.get('answer',''), state.get('evidence',[]), llm)
    print(f'[기능 주장 검증] {report}')
    return {'answer':answer, 'verification':report}


def create_graph():
    graph = StateGraph(RagState)
    graph.add_node('retrieve', retrieve)
    graph.add_node('generate', generate)
    graph.add_node('verify', verify)
    graph.add_edge(START, 'retrieve')
    graph.add_edge('retrieve', 'generate')
    graph.add_edge('generate', 'verify')
    graph.add_edge('verify', END)
    return graph.compile()


def main():
    records = load_and_build()
    print(f'[기능] 색인 항목 {len(records)}건')
    store = build_vector_store(records)
    print(f'[기능] pokemon_metadata 저장 항목 {store._collection.count()}건')
    graph = create_graph()
    while True:
        question = input('\n질문 (종료: q): ').strip()
        if question.lower() in ('q', 'quit', 'exit'):
            break
        if not question:
            continue
        result = graph.invoke({'question': question, 'records': records, 'metadata_store': store})
        print('\n[한국어 답변]\n' + result['answer'])
        if result.get('warning') and result['warning'] != result['answer']:
            print('\n[주의] ' + result['warning'])
        print('\n[근거 문서]')
        for item in result.get('evidence', []):
            print(f'[{item["id"]}] {item["source"]} | {item["title"]} | {item["url"]}')


if __name__ == '__main__':
    main()
