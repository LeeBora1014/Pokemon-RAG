"""
PokéAPI 전체 포켓몬 메타데이터 수집기
- 기존 SAMPLE_NAMES 30개 제한을 제거하고 /pokemon 목록 API에서 전체 리소스를 조회한다.
- 포켓몬 상세 정보, 연결된 종(species) 정보, 폼(form) 정보를 수집한다.
- API 응답 캐시와 진행 상태 파일을 사용해 중단 후 재실행할 수 있다.

실행:
    python pokemon_full_collector.py

주의:
- 전체 리소스 수집은 요청량이 많아 시간이 오래 걸릴 수 있다.
- 첫 실행 이후에는 캐시가 재사용된다.
- 출력 파일:
    pokemon_metadata_full.json
    pokemon_collection_report_full.json
    pokemon_collection_progress.json
    pokeapi_cache/
"""

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

BASE_URL = "https://pokeapi.co/api/v2"
CACHE_DIR = Path("pokeapi_cache")
OUTPUT_FILE = Path("pokemon_metadata_full.json")
REPORT_FILE = Path("pokemon_collection_report_full.json")
PROGRESS_FILE = Path("pokemon_collection_progress.json")

USER_AGENT = "PokemonRAG/1.0 (educational project)"
DELAY_SECONDS = 0.3
MAX_RETRIES = 3
PAGE_SIZE = 1000
CHECKPOINT_EVERY = 10

CACHE_DIR.mkdir(parents=True, exist_ok=True)

COUNTERS = {
    "network_requests": 0,
    "cache_hits": 0,
    "retries": 0,
}


def safe_write_json(path: Path, data) -> None:
    """JSON을 임시 파일에 쓴 뒤 교체하여 저장 중단 시 파일 손상을 줄인다."""
    temp_path = path.with_suffix(path.suffix + ".tmp")
    with temp_path.open("w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)
    temp_path.replace(path)


def get_cache_path(endpoint: str) -> Path:
    safe_name = (
        endpoint.replace("/", "__")
        .replace("?", "__")
        .replace("&", "_")
        .replace("=", "_")
        .replace(":", "_")
    )
    return CACHE_DIR / f"{safe_name}.json"


def endpoint_to_url(endpoint: str) -> str:
    """쿼리 문자열이 있는 목록 API도 올바른 URL로 변환한다."""
    endpoint = endpoint.strip("/")
    if "?" in endpoint:
        path, query = endpoint.split("?", 1)
        return f"{BASE_URL}/{path.rstrip('/')}/?{query}"
    return f"{BASE_URL}/{endpoint}/"


def get_api_data(endpoint: str):
    cache_path = get_cache_path(endpoint)

    if cache_path.exists():
        with cache_path.open("r", encoding="utf-8") as file:
            COUNTERS["cache_hits"] += 1
            return json.load(file)

    request = urllib.request.Request(
        endpoint_to_url(endpoint),
        headers={"User-Agent": USER_AGENT},
    )

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            COUNTERS["network_requests"] += 1
            with urllib.request.urlopen(request, timeout=40) as response:
                data = json.loads(response.read().decode("utf-8"))

            safe_write_json(cache_path, data)
            time.sleep(DELAY_SECONDS)
            return data

        except urllib.error.HTTPError as error:
            # 404와 같은 요청 오류는 재시도해도 해결되지 않는 경우가 많다.
            retryable = error.code in (429, 500, 502, 503, 504)
            if not retryable or attempt == MAX_RETRIES:
                raise
            COUNTERS["retries"] += 1
            time.sleep(attempt * 2)

        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            if attempt == MAX_RETRIES:
                raise
            COUNTERS["retries"] += 1
            time.sleep(attempt * 2)

    raise RuntimeError(f"API 요청 실패: {endpoint}")


def get_all_pokemon_names() -> list[str]:
    """목록 API의 count/next를 이용해 전체 Pokémon 리소스 이름을 조회한다.

    여기서 전체는 PokéAPI의 /pokemon 리소스 전체다.
    따라서 메가진화, 지역 폼, 거다이맥스 등 별도 Pokémon 리소스도 목록에 포함된다.
    """
    names = []
    offset = 0
    total_count = None

    while True:
        data = get_api_data(f"pokemon?limit={PAGE_SIZE}&offset={offset}")
        if total_count is None:
            total_count = data.get("count", 0)
            print(f"PokéAPI 전체 리소스 수: {total_count}")

        results = data.get("results", [])
        names.extend(item["name"] for item in results if item.get("name"))

        print(
            f"목록 조회: {min(offset + len(results), total_count or offset + len(results))}"
            f" / {total_count}"
        )

        if not data.get("next") or not results:
            break
        offset += len(results)

    # 혹시 API 응답에 중복이 있더라도 원래 순서를 유지하며 제거한다.
    names = list(dict.fromkeys(names))
    return names


def collect_pokemon(name: str) -> dict:
    data = get_api_data(f"pokemon/{name}")
    return {
        "id": data["id"],
        "name": data["name"],
        "is_default": data["is_default"],
        "species_name": data["species"]["name"],
        "species_url": data["species"]["url"],
        "types": [
            {"name": item["type"]["name"], "slot": item["slot"]}
            for item in data.get("types", [])
        ],
        "abilities": [
            {
                "name": item["ability"]["name"],
                "is_hidden": item["is_hidden"],
                "slot": item["slot"],
            }
            for item in data.get("abilities", [])
        ],
        "stats": {
            item["stat"]["name"]: item["base_stat"]
            for item in data.get("stats", [])
        },
        "height_dm": data.get("height"),
        "weight_hg": data.get("weight"),
        "forms": [
            {"name": item["name"], "url": item["url"]}
            for item in data.get("forms", [])
        ],
        "sprite_url": (data.get("sprites") or {}).get("front_default"),
        "api_url": f"{BASE_URL}/pokemon/{name}/",
    }


def collect_species(name: str) -> dict:
    data = get_api_data(f"pokemon-species/{name}")
    evolution_chain = data.get("evolution_chain")

    return {
        "id": data["id"],
        "name": data["name"],
        "generation": (
            data["generation"]["name"] if data.get("generation") else None
        ),
        "is_legendary": data.get("is_legendary"),
        "is_mythical": data.get("is_mythical"),
        "evolves_from_species": (
            data["evolves_from_species"]["name"]
            if data.get("evolves_from_species") else None
        ),
        "evolution_chain_url": (
            evolution_chain["url"] if evolution_chain else None
        ),
        "varieties": [
            {
                "is_default": item["is_default"],
                "pokemon_name": item["pokemon"]["name"],
                "pokemon_url": item["pokemon"]["url"],
            }
            for item in data.get("varieties", [])
        ],
        "api_url": f"{BASE_URL}/pokemon-species/{name}/",
    }


def collect_form(name: str) -> dict:
    data = get_api_data(f"pokemon-form/{name}")
    return {
        "id": data["id"],
        "name": data["name"],
        "form_name": data.get("form_name", []),
        "is_default": data.get("is_default"),
        "is_battle_only": data.get("is_battle_only"),
        "is_mega": data.get("is_mega"),
        "pokemon_name": (data.get("pokemon") or {}).get("name"),
        "form_names": data.get("form_names", []),
        "version_group": (
            data["version_group"]["name"]
            if data.get("version_group") else None
        ),
        "api_url": f"{BASE_URL}/pokemon-form/{name}/",
    }


def empty_progress() -> dict:
    return {
        "pokemon_records": [],
        "species_records": {},
        "form_records": {},
        "pokemon_errors": [],
        "species_errors": [],
        "form_errors": [],
        "completed_pokemon_names": [],
        "started_at": datetime.now(timezone.utc).isoformat(),
    }


def load_progress() -> dict:
    if not PROGRESS_FILE.exists():
        return empty_progress()

    try:
        with PROGRESS_FILE.open("r", encoding="utf-8") as file:
            data = json.load(file)
        # 이전/손상된 진행 파일에 누락된 키가 있더라도 기본 구조를 보완한다.
        default = empty_progress()
        default.update(data)
        print(
            "이전 진행 상태를 불러왔습니다:",
            len(default["completed_pokemon_names"]),
            "개 완료",
        )
        return default
    except (json.JSONDecodeError, OSError):
        backup = PROGRESS_FILE.with_suffix(".corrupt.json")
        PROGRESS_FILE.replace(backup)
        print("진행 파일을 읽지 못해 새로 시작합니다. 이전 파일:", backup)
        return empty_progress()


def save_progress(state: dict) -> None:
    state["cache_counters"] = COUNTERS.copy()
    safe_write_json(PROGRESS_FILE, state)


def main() -> None:
    print("=" * 60)
    print("PokéAPI 전체 메타데이터 수집 시작")
    print("=" * 60)

    names = get_all_pokemon_names()
    state = load_progress()

    completed = set(state["completed_pokemon_names"])
    species_records = state["species_records"]
    form_records = state["form_records"]
    pokemon_records = state["pokemon_records"]

    # 전체 목록에서 아직 성공적으로 수집되지 않은 리소스만 처리한다.
    pending_names = [name for name in names if name not in completed]
    print(f"전체 리소스: {len(names)}개")
    print(f"이전 완료: {len(completed)}개")
    print(f"이번 실행 대상: {len(pending_names)}개")

    for index, name in enumerate(pending_names, start=1):
        print(f"\n[{index}/{len(pending_names)}] {name}")

        try:
            pokemon = collect_pokemon(name)
        except Exception as error:
            state["pokemon_errors"].append({
                "name": name,
                "error": str(error),
                "stage": "pokemon",
            })
            print("  포켓몬 정보 실패:", error)
            # 실패 항목은 완료 목록에 넣지 않아 다음 실행에서 재시도한다.
            if index % CHECKPOINT_EVERY == 0:
                save_progress(state)
            continue

        # 성공한 포켓몬 데이터는 먼저 저장해 중간 중단에도 유실을 줄인다.
        pokemon_records.append(pokemon)
        completed.add(name)
        state["completed_pokemon_names"] = sorted(completed)

        species_name = pokemon["species_name"]
        if species_name not in species_records:
            try:
                species_records[species_name] = collect_species(species_name)
                print("  종 정보 성공:", species_name)
            except Exception as error:
                state["species_errors"].append({
                    "name": species_name,
                    "error": str(error),
                    "stage": "species",
                })
                print("  종 정보 실패:", error)

        for form in pokemon.get("forms", []):
            form_name = form.get("name")
            if not form_name or form_name in form_records:
                continue
            try:
                form_records[form_name] = collect_form(form_name)
            except Exception as error:
                state["form_errors"].append({
                    "name": form_name,
                    "error": str(error),
                    "stage": "form",
                })
                print("  폼 정보 실패:", form_name, error)

        if index % CHECKPOINT_EVERY == 0:
            save_progress(state)
            print(
                f"  진행 저장: 포켓몬 {len(pokemon_records)}개, "
                f"종 {len(species_records)}개, 폼 {len(form_records)}개"
            )

    # 실패한 폼/종은 같은 실행 중 연결된 항목에서 다시 마주칠 수 있지만,
    # 여기서는 API 캐시와 최종 오류 보고서를 보존하고 전체 수집을 종료한다.
    state["completed_pokemon_names"] = sorted(completed)
    save_progress(state)

    pokemon_id_counts = Counter(item["id"] for item in pokemon_records)
    pokemon_name_counts = Counter(item["name"] for item in pokemon_records)
    duplicate_pokemon_ids = {
        str(key): count for key, count in pokemon_id_counts.items() if count > 1
    }
    duplicate_pokemon_names = {
        key: count for key, count in pokemon_name_counts.items() if count > 1
    }

    collected_at = datetime.now(timezone.utc).isoformat()
    report = {
        "collected_at": collected_at,
        "pokemon_resource_count_from_api": len(names),
        "pokemon_success_count": len(pokemon_records),
        "pokemon_failure_count": len(state["pokemon_errors"]),
        "species_success_count": len(species_records),
        "species_failure_count": len(state["species_errors"]),
        "form_success_count": len(form_records),
        "form_failure_count": len(state["form_errors"]),
        "unprocessed_pokemon_count": len(set(names) - completed),
        "duplicate_pokemon_ids": duplicate_pokemon_ids,
        "duplicate_pokemon_names": duplicate_pokemon_names,
        "cache": COUNTERS.copy(),
        "pokemon_errors": state["pokemon_errors"],
        "species_errors": state["species_errors"],
        "form_errors": state["form_errors"],
    }

    result = {
        "source": "PokéAPI",
        "collected_at": collected_at,
        "collection_scope": "all resources from /pokemon endpoint",
        "units": {
            "height_dm": "decimeters; multiply by 10 for centimeters",
            "weight_hg": "hectograms; divide by 10 for kilograms",
        },
        "pokemon": pokemon_records,
        "species": species_records,
        "forms": form_records,
        "errors": {
            "pokemon": state["pokemon_errors"],
            "species": state["species_errors"],
            "forms": state["form_errors"],
        },
    }

    safe_write_json(OUTPUT_FILE, result)
    safe_write_json(REPORT_FILE, report)

    print("\n" + "=" * 60)
    print("수집 결과")
    print("=" * 60)
    print(f"PokéAPI 전체 리소스: {len(names)}")
    print(f"포켓몬 수집 성공: {len(pokemon_records)}")
    print(f"포켓몬 수집 실패: {len(state['pokemon_errors'])}")
    print(f"종 정보 수집 성공: {len(species_records)}")
    print(f"종 정보 수집 실패: {len(state['species_errors'])}")
    print(f"폼 정보 수집 성공: {len(form_records)}")
    print(f"폼 정보 수집 실패: {len(state['form_errors'])}")
    print(f"미완료 포켓몬: {len(set(names) - completed)}")
    print(f"실제 API 요청: {COUNTERS['network_requests']}")
    print(f"캐시 사용: {COUNTERS['cache_hits']}")
    print(f"재시도 횟수: {COUNTERS['retries']}")
    print("\n저장 파일:")
    print(" -", OUTPUT_FILE.resolve())
    print(" -", REPORT_FILE.resolve())
    print(" -", PROGRESS_FILE.resolve())
    print(" -", CACHE_DIR.resolve())

    if set(names) - completed or state["pokemon_errors"]:
        print(
            "\n일부 포켓몬 리소스가 미완료 상태입니다. "
            "같은 스크립트를 다시 실행하면 캐시와 진행 파일을 이용해 이어서 수집합니다."
        )
    else:
        print("\n전체 포켓몬 리소스 수집 완료!")


if __name__ == "__main__":
    main()
