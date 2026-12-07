"""Distinguish requests about an ability itself from Pokémon condition searches."""
import re


def standalone_ability_question(question):
    q = question.strip()
    # A request for Pokémon with a given ability is a catalog search.
    if re.search(r'특성\s*(?:을|이|을 가진|이 있는|보유한)|특성인\s*포켓몬|포켓몬\s*(?:목록|찾아|추천)', q):
        if re.search(r'포켓몬|찾아|검색|목록|추천', q):
            return False
    if re.search(r'특성\s*(?:종류|목록|리스트)|어떤\s*특성', q) and not re.search(r'포켓몬의|포켓몬은', q):
        return True
    if re.search(r'(?:특성\s*)?(?:효과|설명|작동|발동)', q) and not re.search(r'포켓몬\s*(?:찾아|검색|목록)', q):
        return True
    return False


def global_ability_list_question(question):
    """A catalog-wide ability list request, rather than a selected species request."""
    return bool(re.search(r'(?:전체\s*)?특성\s*(?:종류|목록|리스트)|(?:모든|전체)\s*특성', question))
