# Pokémon RAG 도감

포켓몬 메타데이터와 외부 위키 문서를 활용한 한국어 질의응답 프로젝트입니다. 교육 과정에서 개인 프로젝트로 진행했으며, 생성형 AI를 활용해 구현하고 직접 요구사항을 구체화하고 검색 결과를 테스트·개선했습니다.

## 주요 기능
- PokéAPI 데이터 수집 및 검색용 텍스트 구성
- OpenAI 임베딩과 ChromaDB 벡터 검색
- LangGraph 검색 → 생성 → 검증 파이프라인
- 외부 위키 검색, 청킹, 캐시, MMR 및 근거 표시
- 포켓몬 이름·폼 식별 및 조건 조회 관련 모듈

교육기관 제공 코드 기반 UI는 제외하고, 공개 RAG 파이프라인을 호출하는 새로운 Streamlit UI를 독립적으로 작성했습니다. 원래 UI의 전용 조건 조회 및 선택 기능은 재현하지 않았으며, 대화 기록은 화면 표시용입니다.

## 실행 방법
Python 가상환경을 생성한 후 저장소 루트에서 실행합니다.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

`.env`에 개인 OpenAI API 키를 입력합니다. 다음 명령으로 데이터를 수집하고 질의응답을 시작합니다.

```powershell
python pokemon_full_collector.py
streamlit run app.py
```

터미널 기반 질의응답을 이용하려면 `python pokemon_rag.py`를 실행합니다.

최초 데이터 수집 및 임베딩은 시간이 걸릴 수 있으며 API 비용이 발생할 수 있습니다. 외부 API와 위키의 이용 조건 및 요청 제한을 준수해야 합니다. 공개본은 구문 검사를 수행했으나 실제 API 호출 및 전체 실행은 재검증하지 않았습니다.

## 구조
- `app.py`: 공개용 Streamlit 채팅 UI
- `pokemon_full_collector.py`: 데이터 수집
- `pokemon_index_text.py`: 검색용 텍스트 생성
- `pokemon_vector_store.py`: 벡터 색인 및 검색
- `pokemon_external_docs.py`: 외부 문서 검색 및 색인
- `pokemon_rag.py`: LangGraph 파이프라인 및 CLI
- 기타 `pokemon_*.py`: 이름·폼·조건 처리, 검색 품질 및 검증 보조 모듈

## 데이터 출처
- [PokéAPI](https://pokeapi.co/)
- [포켓몬 위키](https://pokemon.fandom.com/ko/wiki/)

교육기관 내부 문서, 제공 코드 기반 UI, 인증 정보, 수집 데이터 및 캐시는 포함하지 않았습니다.
