"""Floor-level proposals and paired counts. No fine-resolution input during ranking."""


def nominate(scores, missing, limit=4):
    """Cover distinct misses first. Within a task prefer large reliable exposure and lateral savings."""
    if not scores or not missing:
        raise ValueError('expected paired rows and unused sites')
    if not all(set(missing) <= set(row) for row in scores.values()):
        raise ValueError('candidate missing a task')
    order = []
    covered = set()
    while len(order) < min(limit, len(missing)):
        def gain(key):
            def evidence(r):
                return r['lower'] >= .5 and (r.get('contrast') or 0.) > 1e-7
            rows = [(i, row[key]) for i, row in scores.items()]
            return (sum(i not in covered and evidence(r) for i,r in rows),
                    sum(evidence(r) for i,r in rows),
                    sum(min(1.,r['lower']) for i,r in rows),
                    sum(min(1.,r.get('contrast') or 0.) for i,r in rows),
                    sum(r['lower'] for i,r in rows), -int(key.rsplit('.',1)[-1]))
        best = max(set(missing)-set(order), key=gain)
        order.append(best)
        covered.update(i for i,row in scores.items()
                       if row[best]['lower'] >= .5 and (row[best].get('contrast') or 0.) > 1e-7)
    return order


def compare(rows):
    """Report both raw and predeclared feasibility fallback, with no hit-based post-selection."""
    arms = ['original','small','expanded','safe']
    result = {}
    for n, r in rows.items():
        original, expanded = r['original'], r['expanded']
        fallback = original['known'] and not expanded['known']
        result[n] = dict(r, safe=original if fallback else expanded, fallback=fallback)
    summary = {}
    for a in arms:
        hit = sorted(n for n,r in result.items() if r[a]['strict'])
        ref = {n for n,r in result.items() if r['small']['strict']}
        summary[a] = dict(n=len(rows), count=len(hit), hits=hit,
                          gain=sorted(set(hit)-ref), loss=sorted(ref-set(hit)),
                          lost_known=sorted(n for n,r in result.items() if r['original']['known'] and not r[a]['known']),
                          confirmed=sum(r[a]['confirmed'] for r in result.values()),
                          known=sum(r[a]['known'] for r in result.values()))
    return dict(rows=result, summary=summary, fallback=sorted(n for n,r in result.items() if r['fallback']))
