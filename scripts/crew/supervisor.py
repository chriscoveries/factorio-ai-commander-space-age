"""Local feedback from construction to inventory evidence, replanning and research."""
from expand import grow
from graph import project, survey
from policy import Site
from research import advance


class Supervisor:
    def __init__(self, cfg, receipt):
        self.cfg = cfg
        self.receipt = receipt
        self.next_research = self.next_expansion = self.next_survey = 0
        self.cell = None
        self.previous = None
        self.verified = False
        self.last_stage = None

    def observe(self, tick, sites):
        if not self.cell:
            return None
        link = self.cell[-1]
        source = Site(*link['source'])
        item = link['item']
        if source not in sites or 'output' not in sites[source]:
            return dict(state='source_missing')
        count = (sites[source]['output'] or {}).get(item,0)
        change = None
        if self.previous:
            t0,n0 = self.previous
            if tick <= t0:
                raise RuntimeError('cell observation requires advancing ticks')
            change = count-n0
            self.verified |= change > 0
        self.previous = tick,count
        if count >= 100:
            state = 'output_full'
        elif change is None:
            state = 'baseline'
        elif change > 0:
            state = 'output_increasing'
        elif change < 0:
            state = 'stock_drawn'
        else:
            state = 'no_net_change'
        return dict(state=state,item=item,count=count,change=change,
                    increase_observed=self.verified)

    def tick(self, call, shift, s, crew, sites, apply, build, active):
        cfg = self.cfg
        tick = s['tick']
        result = {}
        if cfg.get('expansion') and tick >= self.next_expansion and active():
            p = grow(call,cfg,crew,self.receipt,apply and build,active)
            # Routine checks stay local. Journal only expansion transitions.
            if p['stage'] != self.last_stage:
                result['expansion'] = p
            self.last_stage = p['stage']
            routes = p.get('routes')
            if routes != self.cell:
                self.cell = routes
                self.previous = None
                self.verified = False
                shift.set_cell(routes or [])
            self.next_expansion = tick + (600 if p['stage'] in ('submitted','construction') else 3600)
        if self.cell:
            was_verified = self.verified
            if self.previous is None and 'output' in result.get('expansion',{}):
                # The scan taken before commissioning may not include the new site.
                count = result['expansion']['output']
                self.previous = tick,count
                result['cell'] = dict(state='output_full' if count>=100 else 'baseline',
                                      count=count,increase_observed=False)
            else:
                result['cell'] = self.observe(tick,sites)
            # Re-evaluate immediately on first evidence, then once per game minute.
            if active() and (tick >= self.next_survey or self.verified != was_verified):
                snap = survey(call,cfg['surface'],cfg['radius'],Site(*cfg['anchor']).pos())
                graph = project(snap,cfg['expansion']['goals'])
                nodes = graph['nodes']
                result['replan'] = dict(tick=snap['tick'],reserves=graph['resources'],
                    truncated=graph['truncated'],minimum_machine_tiles=graph['minimum_new_machine_tiles'],
                    capacity_gaps={k:v['additional'] for k,v in nodes.items() if v['additional']},
                    inspect_flow=[k for k,v in nodes.items() if v['state']=='inspect_flow'])
                self.next_survey=tick+3600
        if cfg.get('research'):
            result['tech'] = s['research'].get('current')
            result['progress'] = s['research'].get('progress')
            if active() and tick>=self.next_research and not result['tech']:
                labs = [set(e.get('input') or {}) for e in sites.values() if e['type']=='lab']
                supplied = set.intersection(*labs) if labs else set()
                result['research'] = advance(call,cfg['research'],supplied,apply,active)
                self.next_research = tick+600
        return result
