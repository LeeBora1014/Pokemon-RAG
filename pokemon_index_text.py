"""기능 — 포켓몬 메타데이터를 항목별 색인 텍스트로 변환한다.

기본 입력:
    pokemon_metadata_sample.json
수집 코드가 저장한 pokemon / species / forms 구조를 사용한다.
"""
import json
from pathlib import Path
from typing import Any

DATA_FILE = Path("pokemon_metadata_full.json")
OUTPUT_FILE = Path("pokemon_index_text_full.json")

# PokéAPI에서 사용하는 영문 이름 중 자주 보이는 항목을 한국어로 표시한다.
# 매핑이 없는 값은 원문을 유지하므로 정보가 사라지지 않는다.
POKEMON_KO = {
    "bulbasaur": "이상해씨", "ivysaur": "이상해풀", "venusaur": "이상해꽃",
    "charmander": "파이리", "charmeleon": "리자드", "charizard": "리자몽",
    "squirtle": "꼬부기", "wartortle": "어니부기", "blastoise": "거북왕",
    "pikachu": "피카츄", "raichu": "라이츄", "eevee": "이브이",
    "greninja": "개굴닌자",
    "gengar": "팬텀", "growlithe": "가디", "arcanine": "윈디",
    "vulpix": "식스테일", "meowth": "나옹", "ponyta": "포니타",
    "slowbro": "야도란", "sandshrew": "모래두지", "wooper": "우파",
    "tauros": "켄타로스",
}
TYPE_KO = {
    "normal": "노말", "fire": "불꽃", "water": "물", "electric": "전기",
    "grass": "풀", "ice": "얼음", "fighting": "격투", "poison": "독",
    "ground": "땅", "flying": "비행", "psychic": "에스퍼", "bug": "벌레",
    "rock": "바위", "ghost": "고스트", "dragon": "드래곤", "dark": "악",
    "steel": "강철", "fairy": "페어리",
}
STAT_KO = {
    "hp": "HP", "attack": "공격", "defense": "방어",
    "special-attack": "특수공격", "special-defense": "특수방어",
    "speed": "스피드",
}
GENERATION_KO = {
    "generation-i": "1세대", "generation-ii": "2세대",
    "generation-iii": "3세대", "generation-iv": "4세대",
    "generation-v": "5세대", "generation-vi": "6세대",
    "generation-vii": "7세대", "generation-viii": "8세대",
    "generation-ix": "9세대",
}


def pokemon_label(name: str) -> str:
    """영문 리소스 이름과 알고 있는 한국어 이름을 함께 표시한다."""
    base = name.split("-")[0]
    ko = POKEMON_KO.get(base)
    if ko:
        suffix = name[len(base):].replace("-", " ").strip()
        return f"{ko} ({name})" + (f" - {suffix}" if suffix else "")
    return name


def yes_no(value: Any) -> str:
    if value is True:
        return "예"
    if value is False:
        return "아니요"
    return "정보 없음"


def build_item_text(pokemon: dict, species: dict | None, forms: list[dict]) -> str:
    """포켓몬 한 항목의 정보를 하나의 검색용 텍스트로 만든다."""
    name = pokemon.get("name", "이름 없음")
    lines = [
        f"포켓몬 이름: {pokemon_label(name)}",
        f"도감 번호: {pokemon.get('id', '정보 없음')}",
        f"기본 형태 여부: {yes_no(pokemon.get('is_default'))}",
    ]

    types = pokemon.get("types") or []
    if types:
        type_names = [
            TYPE_KO.get(t.get("name", ""), t.get("name", ""))
            for t in sorted(types, key=lambda x: x.get("slot", 99))
        ]
        lines.append("타입: " + ", ".join(type_names))

    abilities = pokemon.get("abilities") or []
    if abilities:
        ability_text = []
        for ability in abilities:
            ability_name = ability.get("name", "정보 없음")
            hidden = " (숨겨진 특성)" if ability.get("is_hidden") else ""
            ability_text.append(f"{ability_name}{hidden}")
        lines.append("특성: " + ", ".join(ability_text))

    stats = pokemon.get("stats") or {}
    if stats:
        stat_text = [
            f"{STAT_KO.get(key, key)} {value}"
            for key, value in stats.items()
        ]
        lines.append("기초 능력치: " + ", ".join(stat_text))

    if pokemon.get("height_dm") is not None:
        lines.append(f"키: {pokemon['height_dm'] * 10}cm")
    if pokemon.get("weight_hg") is not None:
        weight_kg = pokemon["weight_hg"] / 10
        lines.append(f"몸무게: {weight_kg:g}kg")

    if species:
        if species.get("generation"):
            generation = species["generation"]
            lines.append(
                "등장 세대: "
                + GENERATION_KO.get(generation, generation)
            )
        lines.append(f"전설의 포켓몬 여부: {yes_no(species.get('is_legendary'))}")
        lines.append(f"환상의 포켓몬 여부: {yes_no(species.get('is_mythical'))}")
        if species.get("evolves_from_species"):
            lines.append(f"진화 전 종: {pokemon_label(species['evolves_from_species'])}")

    if forms:
        form_names = sorted({item.get("name", "") for item in forms if item.get("name")})
        if form_names:
            lines.append("연결된 폼: " + ", ".join(form_names))

    return "\n".join(lines)


def load_and_build(data_file: Path = DATA_FILE) -> list[dict]:
    with data_file.open("r", encoding="utf-8") as f:
        data = json.load(f)

    pokemon_records = data.get("pokemon")
    if not isinstance(pokemon_records, list):
        raise ValueError(
            f"{data_file}의 'pokemon' 값이 리스트가 아닙니다. "
            "수집 JSON의 구조를 확인하세요."
        )

    species_by_name = data.get("species", {})
    forms_by_name = data.get("forms", {})
    if not isinstance(species_by_name, dict):
        species_by_name = {}
    if not isinstance(forms_by_name, dict):
        forms_by_name = {}

    records = []
    for pokemon in pokemon_records:
        species = species_by_name.get(pokemon.get("species_name"))
        form_records = []
        for form in pokemon.get("forms", []):
            form_record = forms_by_name.get(form.get("name"))
            if form_record:
                form_records.append(form_record)

        item_id = f"pokemon-{pokemon.get('id', pokemon.get('name', 'unknown'))}"
        records.append({
            "id": item_id,
            "name": pokemon.get("name", "unknown"),
            "text": build_item_text(pokemon, species, form_records),
            "metadata": {
                "item_id": item_id,
                "pokemon_id": int(pokemon["id"]) if pokemon.get("id") is not None else -1,
                "name": str(pokemon.get("name", "unknown")),
                "species_name": str(pokemon.get("species_name", "")),
                "source": str(data.get("source", "PokéAPI")),
                "source_url": str(pokemon.get("api_url", "")),
                "record_type": "pokemon_metadata",
            },
        })
    return records


def main() -> None:
    records = load_and_build()
    OUTPUT_FILE.write_text(
        json.dumps(records, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"기능 완료: 색인 텍스트 {len(records)}건 생성")
    print(f"저장 파일: {OUTPUT_FILE.resolve()}")
    if records:
        print("\n[첫 번째 항목 예시]")
        print(records[0]["text"])


if __name__ == "__main__":
    main()
