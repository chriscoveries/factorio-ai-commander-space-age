"""One opt-in expansion at a time. Write intent before submitting a build."""
import json
from math import hypot

from footprint import preview, submit, supply_routes
from graph import survey, project
from policy import Site, free


def grow(call, cfg, crew, ledger, apply, active=lambda: True):
    """Return evidence plus the next configuration when a pair is verified."""
    spec = cfg['expansion']
    hub = Site(*cfg['anchor'])
    surface = cfg['surface']
    agent = spec['builder']
    if surface!='nauvis' or hub.name!='crash-site-spaceship' or spec['coal_source'][0]!='mine':
        raise ValueError('expected starter ship on Nauvis and explicit coal patch')
    if agent not in cfg['agents']:
        raise ValueError('builder must be in the crew')
    if ledger.exists():
        saved = json.loads(ledger.read_text())
        if saved['config']!=cfg:
            raise RuntimeError('expansion receipt belongs to a different configuration')
        pair = saved['candidate']
        if 'job' not in saved:
            return dict(stage='reconcile_submission',candidate=pair)
        status = call('job_status',id=saved['job'])
        x,y = pair['at']
        if (status.get('label')!=f'crew:site:{surface}:{x}:{y}' or status.get('agent')!=agent
                or status.get('created_tick',-1)<saved['tick']):
            return dict(stage='job_identity_mismatch')
        if status.get('state')!='done' or status.get('counts',{}).get('done') != 2:
            return dict(stage='construction',job=saved['job'],state=status.get('state'))
        entities = call('inspect_entities',surface=surface,position=dict(x=x,y=y),radius=3,
                        types=['mining-drill','furnace'])['entities']
        by_site = {Site(e['name'],e['x'],e['y']):e for e in entities}
        furnace = Site('stone-furnace',x,y+2)
        if furnace not in by_site or Site('burner-mining-drill',x,y) not in by_site:
            return dict(stage='site_changed')
        plates = (by_site[furnace].get('output') or {}).get(pair['plate'],0)
        return dict(stage='stock_present' if plates else 'commissioning',output=plates,job=saved['job'],
                    routes=supply_routes(pair,spec['coal_source'],cfg['anchor']))

    snapshot = survey(call,surface,cfg['radius'],hub.pos())
    graph = project(snapshot,spec['goals'])
    report = dict(stage='survey',tick=snapshot['tick'],graph=graph)
    if not free(crew[agent],surface):
        return dict(report,stage='builder_busy')
    power = snapshot['power']
    if power.get('boilers_no_fuel') or any(n.get('low') for n in power.get('networks',[])):
        return dict(report,stage='power_first')
    pair = preview(call,snapshot,graph,agent,hub.pos())
    if not pair:
        return dict(report,stage='no_feasible_pair')
    x,y = pair['at']
    if hypot(x-hub.x,y-hub.y)+3 > cfg['radius']:
        return dict(report,stage='outside_service_area')
    report.update(stage='preview',candidate=pair)
    if len(cfg['routes'])>61 or any(r['target']==cfg['anchor'] and r['item']==pair['plate']
                                   for r in cfg['routes']):
        return dict(report,stage='route_conflict')
    src=Site(*spec['coal_source'])
    coal = call('resource_entities',surface=surface,name='coal',
                area=[[src.x-9,src.y-9],[src.x+9,src.y+9]],limit=1)
    if not coal.get('entities'):
        return dict(report,stage='no_coal_source')
    if not apply or pair['missing'] or not active():
        return report
    # Recheck the save, roster and game mode after scanning and before any write.
    now = call('ping')
    flags = call('get_config')
    if (now.get('players')!=1 or not snapshot['tick'] <= now['tick'] <= snapshot['tick']+600
            or flags.get('allow_cheats') is not False or flags.get('free_materials') is not False):
        return dict(report,stage='review_snapshot')
    saved = dict(config=cfg,candidate=pair,tick=snapshot['tick'])
    with ledger.open('x') as f:
        json.dump(saved,f)
    result = submit(call,pair,active)
    if result.get('accepted') and result.get('job'):
        saved['job'] = result['job']
        tmp = ledger.with_suffix('.tmp')
        tmp.write_text(json.dumps(saved))
        tmp.replace(ledger)
    return dict(report,stage='submitted' if 'job' in saved else 'reconcile_submission',
                job=saved.get('job'))
