"""기능 — 기능 색인 텍스트를 임베딩하고 ChromaDB에 저장한다.

필요한 .env 설정:
    OPENAI_API_KEY=your_api_key
    EMBEDDING_MODEL=text-embedding-3-small
    OPENAI_BASE_URL=https://api.openai.com/v1

주의:
- OpenAI에서 해당 임베딩 모델 및 OpenAI 호환 Embeddings API를 사용할 수 있어야 한다.
- 이 코드는 기존 컬렉션을 삭제하지 않는다.
- 같은 ID는 갱신하지만, 이번 입력에서 빠진 과거 ID는 자동 삭제하지 않는다.
"""
import os
from pathlib import Path
import re

import chromadb
from dotenv import load_dotenv
from langchain_chroma import Chroma
from langchain_openai import OpenAIEmbeddings

from pokemon_index_text import POKEMON_KO, load_and_build

load_dotenv()

OPENAI_BASE_URL = "https://api.openai.com/v1"
COLLECTION_NAME = "pokemon_metadata"
PERSIST_DIRECTORY = Path("chroma_db")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")
SEARCH_TOP_K = max(1, int(os.getenv("SEARCH_TOP_K", "3")))

# 검색어에 명시된 폼만 선택한다. 지역명만으로 모자 폼을 추정하지 않는다.
REGION_ALIASES = {
    "관동": "kanto", "성도": "johto", "호연": "hoenn",
    "신오": "sinnoh", "하나": "unova", "칼로스": "kalos",
    "알로라": "alola", "가라르": "galar",
}
FORM_MARKERS = ("폼", "모습", "형태", "모자", "cap", "form", "mega", "메가", "gigantamax", "거다이맥스")


def get_embeddings() -> OpenAIEmbeddings:
    """OpenAI Embeddings API에 연결할 임베딩 객체를 만든다."""
    key = os.getenv("OPENAI_API_KEY", "").strip()
    if not key:
        raise RuntimeError(
            "OPENAI_API_KEY가 없습니다. 프로젝트 폴더의 .env 파일에 OPENAI_API_KEY를 설정하세요."
        )

    base_url = os.getenv("OPENAI_BASE_URL", OPENAI_BASE_URL).strip()
    model = os.getenv("EMBEDDING_MODEL", "text-embedding-3-small").strip()

    return OpenAIEmbeddings(
        model=model,
        api_key=key,
        base_url=base_url,
    )


def build_vector_store(records: list[dict]) -> Chroma:
    """전달받은 색인 텍스트를 ChromaDB에 저장한다."""
    if not records:
        raise RuntimeError(
            "색인할 포켓몬 데이터가 없습니다. 기능 입력 파일 경로와 결과를 확인하세요."
        )

    PERSIST_DIRECTORY.mkdir(parents=True, exist_ok=True)
    embeddings = get_embeddings()

    client = chromadb.PersistentClient(path=str(PERSIST_DIRECTORY))
    store = Chroma(
        client=client,
        collection_name=COLLECTION_NAME,
        embedding_function=embeddings,
    )

    ids = [record["id"] for record in records]
    texts = [record["text"] for record in records]
    metadatas = [record["metadata"] for record in records]

    if len(ids) != len(set(ids)):
        raise RuntimeError("색인 데이터에 중복 ID가 있습니다. 기능 결과를 확인하세요.")

    # 이미 색인된 ID는 다시 임베딩하지 않는다. 신규 항목만 추가한다.
    existing_ids = set()
    for start in range(0, len(ids), 200):
        existing = store._collection.get(ids=ids[start:start + 200], include=[])
        existing_ids.update(existing["ids"])

    missing = [i for i, item_id in enumerate(ids) if item_id not in existing_ids]
    if missing:
        store.add_texts(
            texts=[texts[i] for i in missing],
            metadatas=[metadatas[i] for i in missing],
            ids=[ids[i] for i in missing],
        )
    print(f"기존 색인: {len(existing_ids)}건 / 새로 색인: {len(missing)}건")

    return store



def normalize_query(query: str) -> str:
    """공백과 구두점만 제거한다. 이름 내부의 글자는 바꾸지 않는다."""
    return re.sub(r"[\s?!.,·]+", "", query).lower()


# PokéAPI 원본에는 한국어 특성명이 없으므로 확인된 번역만 표시한다.
# 번역이 없는 특성은 원문을 유지하여 잘못된 이름을 만들어내지 않는다.
ABILITY_KO = {
    "static": "정전기", "lightning-rod": "피뢰침", "blaze": "맹화",
    "solar-power": "선파워", "tough-claws": "단단한발톱", "drought": "가뭄",
    "thick-fat": "두꺼운지방", "overgrow": "심록", "chlorophyll": "엽록소",
    "torrent": "급류", "rain-dish": "젖은접시", "shield-dust": "인분",
    "run-away": "도주", "adaptability": "적응력", "levitate": "부유",
    "cursed-body": "저주받은바디", "intimidate": "위협", "flash-fire": "타오르는불꽃",
    "pressure": "프레셔", "inner-focus": "정신력", "synchronize": "싱크로",
    "multiscale": "멀티스케일", "prankster": "짓궂은마음", "sturdy": "옹골참",
}
FORM_KO = {
    "mega-x": "메가진화 X", "mega-y": "메가진화 Y", "mega": "메가진화",
    "gmax": "거다이맥스", "alola": "알로라의 모습", "galar": "가라르의 모습",
    "hisui": "히스이의 모습", "paldea": "팔데아의 모습",
}


def korean_pokemon_name(name: str) -> str:
    base, _, suffix = name.partition("-")
    label = POKEMON_KO.get(base, base)
    if not suffix:
        return label
    if suffix in FORM_KO:
        return f"{FORM_KO[suffix]} {label}" if suffix.startswith("mega") else f"{label} ({FORM_KO[suffix]})"
    if suffix.endswith("-cap"):
        region = suffix[:-4]
        ko_region = next((ko for ko, en in REGION_ALIASES.items() if en == region), region)
        return f"{ko_region}지방 모자 {label}"
    return f"{label} ({suffix})"


def requests_specific_form(query: str) -> bool:
    """폼을 명시한 질문인지 검사한다. 이름 인식 실패 시 유사도 검색으로 대체하지 않는다."""
    normalized = normalize_query(query)
    return any(marker in normalized for marker in FORM_MARKERS)


def matching_named_records(query: str, records: list[dict]) -> tuple[list[dict], bool]:
    """Resolve named species and explicit forms without treating capability questions as form requests."""
    from pokemon_features import mentioned_species, is_capability_question
    from pokemon_korean_names import load_names
    normalized = normalize_query(query)
    by_name = {r['name']: r for r in records}
    names = load_names()
    # Exact form IDs take priority over species names.
    explicit_ids = sorted((name for name in by_name if '-' in name and
                           re.search(r'(?<![a-z-])'+re.escape(name)+r'(?![a-z-])', query, re.I)),
                          key=len, reverse=True)
    if explicit_ids:
        return [by_name[explicit_ids[0]]], True
    species_list = mentioned_species(query)
    if not species_list:
        return [], False if is_capability_question(query) else requests_specific_form(query)
    # For multi-species evolution questions, keep all named species for retrieval.
    capability = is_capability_question(query)
    explicit_mega = ('메가' in normalized or 'mega' in normalized) and not capability
    explicit_gmax = any(x in normalized for x in ('거다이맥스','gigantamax','gmax'))
    region = next((en for ko,en in REGION_ALIASES.items() if ko in normalized or en in normalized), None)
    if explicit_mega or explicit_gmax or (region and requests_specific_form(query)):
        # An explicit form target may be identified as '메가리자몽', not '리자몽'.
        target = species_list[0]
        family = [r for r in records if r['metadata'].get('species_name') == target]
        if explicit_mega:
            forms = [r for r in family if re.search(r'-mega(?:-[xy])?$',r['name'])]
            suffix = re.search(r'(?:메가\s*'+re.escape(names.get(target,target))+
                               r'|mega\s*'+re.escape(target)+r'|메가)\s*([xy])(?=$|[^a-z])', query, re.I)
            if suffix:
                forms = [r for r in forms if r['name'].endswith('-mega-'+suffix.group(1).lower())]
            return forms, True
        if explicit_gmax:
            return [r for r in family if r['name'].endswith('-gmax')], True
        suffix = '-'+region
        return [r for r in family if r['name'].endswith(suffix)], True
    found = []
    for species in species_list:
        family = [r for r in records if r['metadata'].get('species_name') == species]
        default = next((r for r in family if r['name']==species), None)
        if default is None:
            default_names = __import__('pokemon_korean_names').default_form_names()
            default = next((r for r in family if r['name'] in default_names), None)
        if default:
            found.append(default)
    return found, False


def find_named_record(query: str, records: list[dict]) -> tuple[dict | None, bool]:
    """기존 함수와의 호환용: 여러 폼 중 첫 항목만 반환한다."""
    matches, explicit = matching_named_records(query, records)
    return (matches[0] if matches else None), explicit


def search_pokemon(store: Chroma, query: str, records: list[dict], top_k: int = SEARCH_TOP_K):
    """정확한 이름/폼 우선, 나머지는 벡터 유사도 검색. 중복 ID는 제거."""
    matches, explicit = matching_named_records(query, records)
    if explicit and not matches:
        return [], "요청한 특수 폼을 현재 색인 데이터에서 확인할 수 없습니다. 다른 포켓몬이나 일반형으로 대체하지 않습니다."

    pinned = []
    from langchain_core.documents import Document
    for record in matches[:top_k]:
        result = store._collection.get(ids=[record["id"]], include=["documents", "metadatas"])
        if result["ids"]:
            pinned.append((Document(page_content=result["documents"][0],
                                    metadata=result["metadatas"][0]), None))
    if explicit:
        # 폼을 지정한 경우 다른 폼의 벡터 결과를 혼합하지 않는다.
        return pinned, None

    used = {doc.metadata.get("item_id") for doc, _ in pinned}
    combined = list(pinned)
    if len(combined) < top_k:
        for document, distance in store.similarity_search_with_score(query, k=top_k + len(pinned)):
            item_id = document.metadata.get("item_id")
            if item_id not in used:
                combined.append((document, distance))
                used.add(item_id)
            if len(combined) >= top_k:
                break
    return combined[:top_k], None


def display_document(document) -> str:
    """ChromaDB에 저장된 원문은 유지하고 콘솔 표시만 한국어화한다."""
    name = document.metadata.get("name", "")
    lines = document.page_content.splitlines()
    output = []
    for line in lines:
        if line.startswith("포켓몬 이름:"):
            output.append(f"포켓몬 이름: {korean_pokemon_name(name)}")
        elif line.startswith("특성:"):
            abilities = []
            for part in line.partition(":")[2].strip().split(", "):
                hidden = " (숨겨진 특성)" if part.endswith(" (숨겨진 특성)") else ""
                en = part.removesuffix(hidden)
                abilities.append(ABILITY_KO.get(en, en) + hidden)
            output.append("특성: " + ", ".join(abilities))
        elif line.startswith("진화 전 종:"):
            original = line.partition(":")[2].strip()
            base = re.search(r"\(([^()]+)\)", original)
            output.append("진화 전 종: " + korean_pokemon_name(base.group(1) if base else original))
        elif line.startswith("연결된 폼:"):
            raw = line.partition(":")[2].strip()
            output.append("연결된 폼: " + ", ".join(korean_pokemon_name(x.strip()) for x in raw.split(", ")))
        else:
            output.append(line)
    return "\n".join(output)


def main() -> None:
    print("기능 색인 텍스트를 불러오는 중...")
    records = load_and_build()
    print(f"입력 색인 항목: {len(records)}건")

    print(f"임베딩 모델: {os.getenv('EMBEDDING_MODEL', 'text-embedding-3-small')}")
    print("ChromaDB 색인 중... (데이터 양에 따라 시간이 걸릴 수 있습니다.)")

    try:
        store = build_vector_store(records)
    except Exception as exc:
        raise RuntimeError(
            "기능 색인에 실패했습니다. OpenAI 키, API 주소, 임베딩 모델명, "
            "패키지 버전 및 네트워크 연결을 확인하세요. "
            f"원래 오류: {type(exc).__name__}: {exc}"
        ) from exc

    stored_count = store._collection.count()

    print("\n" + "=" * 50)
    print("기능 색인 완료")
    print("=" * 50)
    print(f"이번 입력 항목: {len(records)}건")
    print(f"컬렉션 전체 저장 문서 수: {stored_count}건")
    print(f"컬렉션: {COLLECTION_NAME}")
    print(f"저장 경로: {PERSIST_DIRECTORY.resolve()}")

    query = input("\n검색 테스트 질문을 입력하세요 (예: 피카츄의 타입과 특성): ").strip()
    if not query:
        return

    try:
        results, notice = search_pokemon(store, query, records, top_k=SEARCH_TOP_K)
    except Exception as exc:
        raise RuntimeError(
            "검색 중 오류가 발생했습니다. 임베딩 설정과 ChromaDB 저장 상태를 확인하세요. "
            f"원래 오류: {type(exc).__name__}: {exc}"
        ) from exc

    print("\n[검색 결과: 정확한 이름 우선 + 유사도 검색]")
    if notice:
        print(notice)
    if not results:
        print("검색 결과가 없습니다.")
        return

    for index, (document, score) in enumerate(results, start=1):
        score_label = f"{score:.4f}" if score is not None else "정확한 이름 일치 (벡터 거리 미측정)"
        print(f"\n{index}. 거리 점수: {score_label}")
        print("이름:", korean_pokemon_name(document.metadata.get("name", "")))
        print(display_document(document))


if __name__ == "__main__":
    main()
