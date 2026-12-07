"""Topic-sensitive retrieval hints and conservative answer checks."""
import re

def classify_topic(question):
    if re.search(r"Z\s*기술|Z기술|제트기술|전용\s*Z|필살피카슛|1000만볼트", question, re.I):
        return 'z_move'
    if re.search(r"다른\s*(?:모습|폼|형태)|모습이|폼이|코스튬|모자|변신|폼체인지", question):
        return 'forms'
    if re.search(r"비교|차이|대결|어느\s*쪽|누가\s*더", question):
        return 'compare'
    return 'general'

def expanded_queries(question, aliases):
    topic = classify_topic(question)
    hints = {'forms': ['폼', '다른 모습', '모자', '코스튬'],
             'z_move': ['Z기술', '전용 Z기술'],
             'compare': ['비교', '차이']}
    queries = [question]
    for name in aliases[:2]:
        queries.append(name)
        for word in hints.get(topic, []):
            queries.append(f'{name} {word}')
    if topic == 'z_move' and any(name == '피카츄' or name.lower() == 'pikachu' for name in aliases):
        queries.extend(['필살피카슛', '1000만볼트'])
    return list(dict.fromkeys(queries))[:12]

def validate_citations(answer, evidence):
    """Reject invented citation labels; this is not semantic entailment verification."""
    valid = {item['id'] for item in evidence}
    cited = set(re.findall(r'\[((?:M|W)\d+)\]', answer))
    if cited - valid:
        return False
    return True
