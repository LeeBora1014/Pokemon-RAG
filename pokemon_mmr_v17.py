"""기능: 검색 관련성과 근거 다양성을 함께 고려한 MMR."""
import math


def cosine(a,b):
    ab=sum(x*y for x,y in zip(a,b))
    na=math.sqrt(sum(x*x for x in a)); nb=math.sqrt(sum(x*x for x in b))
    return ab/(na*nb) if na and nb else 0.0


def mmr_select(candidates, query, embedding, limit=4, diversity=0.35, per_url=2):
    """candidates: (distance, doc) 목록; 반환: (distance, doc)."""
    if not candidates: return []
    limit=max(1,int(limit)); diversity=min(1.0,max(0.0,float(diversity)))
    # 실제 검색에 사용한 임베딩 모델로 문서와 질문을 같은 공간에 매핑
    qvec=embedding.embed_query(query)
    vectors=embedding.embed_documents([doc.page_content for _,doc in candidates])
    relevance=[cosine(qvec,v) for v in vectors]
    # Prefer one chunk per source when enough distinct sources exist.
    # Exact duplicate chunks are never selected even if they have different IDs.
    dedup=[]; seen=set()
    for i,(_,doc) in enumerate(candidates):
        key=(doc.metadata.get('source_url',''), ' '.join(doc.page_content.split()))
        if key not in seen:
            seen.add(key); dedup.append(i)
    remaining=set(dedup)
    unique_urls={candidates[i][1].metadata.get('source_url','') for i in remaining}
    per_url=1 if len(unique_urls)>=limit else per_url
    picked=[]; counts={}
    while remaining and len(picked)<limit:
        best=None; score_best=float('-inf')
        for i in sorted(remaining):
            url=candidates[i][1].metadata.get('source_url','')
            if counts.get(url,0)>=per_url: continue
            redundancy=max((cosine(vectors[i],vectors[j]) for j in picked),default=0)
            score=(1-diversity)*relevance[i]-diversity*redundancy
            if score>score_best: best=i; score_best=score
        if best is None: break
        picked.append(best); remaining.remove(best)
        url=candidates[best][1].metadata.get('source_url','')
        counts[url]=counts.get(url,0)+1
    return [candidates[i] for i in picked]
