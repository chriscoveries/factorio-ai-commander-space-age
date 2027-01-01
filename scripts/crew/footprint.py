"""One direct-feed starter blueprint. Only submit() can order construction."""
from math import floor
from graph import PLATES


def supply_routes(candidate, coal, warehouse):
    """Two fuel edges and one plate handoff. Mine at the declared coal source."""
    x,y = candidate['at']
    drill = ['burner-mining-drill',x,y]
    furnace = ['stone-furnace',x,y+2]
    key = f'cell-{x}-{y}'
    return [dict(key=key+suffix,source=coal,target=target,item='coal',slot='fuel',
                 low=3,high=12,batch=10,rate=rate,priority=1,radius=14)
            for suffix,target,rate in [('-drill',drill,3),('-furnace',furnace,2)]] + [
            dict(key=key+'-output',source=furnace,target=warehouse,item=candidate['plate'],
                 slot='chest',low=30,high=100,batch=50,keep=4,priority=2)]


def layout(x,y):
    """One pair from Commander's burner_row. Direction south drops ore into the furnace."""
    return [dict(name='burner-mining-drill',x=x,y=y,d='south'),
            dict(name='stone-furnace',x=x,y=y+2,d='north')]


def clearance(x,y):
    # Clearance probes only. Never send these entities to build.
    return [dict(name='wooden-chest',x=i+.5,y=j+.5)
            for i in range(x-2,x+2) for j in range(y-2,y+4)
            if i in (x-2,x+1) or j in (y-2,y+3)]


def sites(tiles, resource, near):
    ore = {(floor(e['x']),floor(e['y'])):e['amount'] for e in tiles if e['name']==resource}
    occupied = {(floor(e['x']),floor(e['y'])) for e in tiles}
    candidates = []
    for x,y in ore:
        patch = [(x-1,y-1),(x-1,y),(x,y-1),(x,y)]
        if not all(p in ore for p in patch):
            continue
        covered = sum((i,j) in occupied for i in (x-1,x) for j in (y+1,y+2))
        if covered:
            continue
        distance = abs(x-near['x']) + abs(y+2-near['y'])
        candidates.append((distance,-sum(ore[p] for p in patch),x,y))
    return sorted(candidates)


def check(call, surface, agent, x, y):
    def probe(entities):
        result = call('check_placement',surface=surface,mode='character',agent=agent,
                      entities=entities,atomic=True,verify_owned=True)
        status = result['preflight']
        if status.get('ok') == len(entities) and not result.get('conflicts'):
            return result
        return None
    pair = probe(layout(x,y))
    if pair and probe(clearance(x,y)):
        return pair
    return None


def submit(call, candidate, active=lambda: True):
    """Submit only the two real entities, once, after a fresh claim and site check."""
    x,y = candidate['at']
    agent,surface = candidate['agent'],candidate['surface']
    key = f'crew:site:{surface}:{x}:{y}'
    if not call('agent_claim',id=agent,job_id=key,require_idle=True).get('claimed'):
        return dict(accepted=False,reason='busy')
    try:
        worker = call('control_agent',id=agent,action='status')
        if worker.get('surface')!=surface or worker.get('claimed_job')!=key:
            return dict(accepted=False,reason='worker_changed')
        fresh = check(call,surface,agent,x,y)
        if not fresh or fresh.get('missing') or not active():
            return dict(accepted=False,reason='site_or_materials_changed')
        return call('build',mode='character',agent=agent,surface=surface,atomic=True,
                    label=key,entities=layout(x,y))
    finally:
        # Build now owns its queue entry. Only drop the short submission lock.
        call('agent_release',id=agent,job_id=key)


def preview(call, snapshot, projection, agent, near, limit=12):
    """Require deficits on both ends of the link. Never turn an idle furnace into a build order."""
    nodes = projection['nodes']
    surface = snapshot['surface']
    for plate,ore in sorted(PLATES.items()):
        if any(nodes.get(k,{}).get('state')!='capacity_gap' for k in (plate,ore)):
            continue
        for patch in snapshot['deposits']['clusters']:
            if patch['resource'] != ore:
                continue
            x1,y1,x2,y2=patch['box']
            if (x2-x1)*(y2-y1)>1048576:
                continue
            tiles = call('resource_entities',surface=surface,area=[[x1,y1],[x2,y2]],limit=2000)['entities']
            if len(tiles)>=2000:
                continue
            for distance,negative,x,y in sites(tiles,ore,near)[:limit]:
                result = check(call,surface,agent,x,y)
                if result:
                    return dict(plate=plate,ore=ore,agent=agent,surface=surface,at=[x,y],
                                entities=layout(x,y),missing=result.get('missing') or {},
                                need=result['need'],machine_tiles=8,clearance_tiles=16,
                                distance=distance,under_drill=-negative,increment_per_min=15)
    return None
