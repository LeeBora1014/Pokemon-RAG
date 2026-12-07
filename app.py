"""Independent Streamlit interface for the public RAG pipeline."""
import streamlit as st
from pokemon_rag import create_graph, load_and_build, build_vector_store

st.set_page_config(page_title='Pokémon RAG 도감', page_icon='🔎')
st.title('Pokémon RAG 도감')
st.caption('포켓몬 정보 검색 및 근거 기반 질의응답')

@st.cache_resource
def initialize():
    records = load_and_build()
    return records, build_vector_store(records), create_graph()

if 'history' not in st.session_state:
    st.session_state.history = []
if st.sidebar.button('대화 초기화'):
    st.session_state.history = []

try:
    with st.spinner('검색 데이터 준비 중...'):
        records, store, graph = initialize()
except Exception:
    st.error('초기화 실패: 데이터 수집 여부, API 키 및 터미널 로그를 확인하세요.')
    st.stop()

st.sidebar.caption(f'색인 대상: {len(records):,}건')

def show_result(result):
    st.markdown(result.get('answer') or '답변을 확인할 수 없습니다.')
    if result.get('warning') and result['warning'] != result.get('answer'):
        st.warning(result['warning'])
    with st.expander('검색 근거 및 출처'):
        for item in result.get('evidence', []):
            st.write(f"[{item.get('id', '')}] {item.get('source', '')} | {item.get('title', '')}")
            url = item.get('url', '')
            if url.startswith(('https://', 'http://')):
                st.write(url)
            st.write(item.get('content', '')[:1200])

for question, result in st.session_state.history:
    with st.chat_message('user'):
        st.write(question)
    with st.chat_message('assistant'):
        show_result(result)

question = st.chat_input('포켓몬에 대해 질문하세요')
if question and question.strip():
    with st.chat_message('user'):
        st.write(question)
    with st.chat_message('assistant'):
        try:
            with st.spinner('검색 및 답변 생성 중...'):
                result = graph.invoke({'question': question.strip(), 'records': records, 'metadata_store': store})
            show_result(result)
            st.session_state.history.append((question, {k: result[k] for k in ('answer', 'warning', 'evidence') if k in result}))
        except Exception:
            st.error('질의 처리에 실패했습니다. API 설정 및 터미널 로그를 확인하세요.')
