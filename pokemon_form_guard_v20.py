"""Conservative form existence guard using the locally indexed PokéAPI metadata."""
import re
from pokemon_features import raw_data

def unavailable_form_answer(question, species):
    if not species or not re.search(r"메가\s*|mega", question, re.I):
        return None
    if not re.search(r"타입|특성|모습|폼|진화|가능", question):
        return None
    forms = [p for p in raw_data()["pokemon"] if p["species_name"] == species and ("-mega" in p["name"])]
    if forms:
        return None
    return ("요청하신 **메가진화 형태**는 현재 수집된 PokéAPI 메타데이터에서 확인되지 않습니다. "
            "일반 형태의 타입이나 특성을 메가진화 정보로 대신 표시하지 않았습니다.", [])
