"""v17: RAG 답변의 주장별 인용 근거 대조. 메타데이터 직출력은 대상이 아님."""
import json
import re

CITE = re.compile(r"\[((?:M|W)\d+)\]")


def factual_lines(answer):
    """문장과 목록 항목을 분리하되 인용 번호와 원문을 보존한다."""
    lines = []
    for line in answer.splitlines():
        if not line.strip():
            continue
        # 한 줄의 여러 완결 문장을 분리하되 소수점 등은 유지
        parts = re.split(r"(?<=[.!?])\s+(?=[가-힣A-Za-z0-9*])", line)
        lines.extend(p.strip() for p in parts if p.strip())
    return lines


def verify_answer(answer, evidence, llm_factory):
    """LLM 판정 실패 시 검증 성공을 주장하지 않고 안전하게 안내한다.

    각 주장은 명시적으로 인용한 문서의 본문만으로 판정한다.
    """
    if answer.startswith('답변 생성에 실패') or answer.startswith('답변에 유효하지 않은'):
        return answer, {'status':'skipped', 'checked':0, 'removed':0}
    sources = {e['id']: e for e in evidence if e.get('id') and e.get('content')}
    parts = factual_lines(answer)
    if not parts:
        return answer, {'status':'empty', 'checked':0, 'removed':0}
    payload = []
    for i, part in enumerate(parts):
        ids = list(dict.fromkeys(CITE.findall(part)))
        payload.append({'index':i, 'claim':part, 'cited_ids':ids,
                        'sources':[{'id':key, 'title':sources[key].get('title',''),
                                    'text':sources[key]['content'][:2500]}
                                   for key in ids if key in sources]})
    prompt = ('당신은 RAG 주장-출처 검증기입니다. 답변이 사실인지 외부 지식으로 판단하지 마세요. '
              '각 주장의 명시된 인용 문서에 해당 주장을 직접 뒷받침하는 문구가 있는지만 판단하세요. '
              '다른 문서, 일반 상식, 영화/애니 설정으로 보충하지 마세요. '
              '문서가 포켓몬 특성 이름만 포함하고 게임 내 효과가 없으면 효과 설명은 미지원입니다. '
              '문서의 명시적 사실과 충돌하거나 직접 뒷받침되지 않으면 false. '
              '제목/인사말처럼 사실 주장이 아닌 줄은 true로 판정하되 출처 없는 사실 주장은 false. '
              '오직 JSON 객체 {"decisions":[{"index":0,"supported":true,"reason":"짧은 이유"}]}를 '
              '모든 index에 대해 반환하세요.\n' + json.dumps(payload,ensure_ascii=False))
    try:
        raw = str(llm_factory().invoke(prompt).content)
        match = re.search(r'\{[\s\S]*\}',raw)
        data = json.loads(match.group() if match else raw)
        decisions = data['decisions']
        verdict = {}
        for entry in decisions:
            idx = entry.get('index'); value = entry.get('supported')
            if type(idx) is int and 0 <= idx < len(parts) and type(value) is bool and idx not in verdict:
                verdict[idx] = value
        if len(verdict) != len(parts):
            raise ValueError('검증 결과 누락')
    except Exception as exc:
        print('[기능 검증 실패]',type(exc).__name__)
        return ('근거 검증을 완료하지 못했습니다. 정확성을 보장할 수 없어 답변을 표시하지 않습니다. '
                '잠시 후 다시 시도해 주세요.'), {'status':'failed','checked':len(parts),'removed':len(parts)}
    kept=[]
    for i, part in enumerate(parts):
        ids = CITE.findall(part)
        if verdict[i] and all(k in sources for k in ids):
            kept.append(part)
    removed=len(parts)-len(kept)
    if not kept:
        return '인용한 자료에서 직접 확인되는 설명이 없어 답변을 보류합니다.', {'status':'filtered','checked':len(parts),'removed':removed}
    output='\n\n'.join(kept)
    if removed:
        output += f'\n\n*출처로 뒷받침되지 않은 설명 {removed}개를 제외했습니다.*'
    return output, {'status':'passed' if not removed else 'filtered','checked':len(parts),'removed':removed}
