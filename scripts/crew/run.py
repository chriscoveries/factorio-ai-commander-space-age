"""Bounded crew shift. Preview only unless explicitly started with --apply."""
import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
from bridge import Bridge
from policy import Route, Site, plan, free
from graph import project, survey
from research import advance
from expand import grow


def configure(cfg):
    if not cfg.get('surface') or not cfg.get('agents') or not 1 <= cfg['radius'] <= 128:
        raise ValueError('provide a surface, an explicit roster and a scan radius')
    if len(cfg['routes']) > 64 or not (cfg['routes'] or cfg.get('expansion')):
        raise ValueError('provide delivery routes or an expansion goal')
    if not all(isinstance(k,str) and k and isinstance(v,str) and v for k,v in cfg['agents'].items()):
        raise ValueError('agents must be an ID to name map')
    routes = []
    for d in cfg['routes']:
        r = Route(**dict(d,source=Site(*d['source']),target=Site(*d['target'])))
        if any(old.key == r.key or old.claim == r.claim for old in routes):
            raise ValueError('duplicate key or destination')
        if any(old.stock_key==r.stock_key and old.keep!=r.keep for old in routes):
            raise ValueError('shared source must have one reserve')
        routes.append(r)
    return routes


class Shift:
    def __init__(self, cfg):
        self.cfg = cfg
        self.routes = configure(cfg)
        self.last = None
        self.pending = {}
        self.failures = Counter()
        self.retry = Counter()
        self.totals = Counter()
        self.activity = {}
        self.time = {k:Counter() for k in cfg['agents']}

    def step(self, state, crew, sites, send=None, recover=None):
        tick = state['tick']
        if self.last is not None:
            if tick < self.last or tick-self.last > 3600:
                raise RuntimeError('timeline changed')
            if tick == self.last:
                return None
            for k,category in self.activity.items():
                self.time[k][category] += tick-self.last
        self.last = tick
        evidence = {}
        busy = {r.key for r in self.routes if self.retry[r.key]>tick or self.failures[r.key]>=3}
        reservations = Counter()
        occupied = {a.get('claimed_job') for a in crew.values()} | set(state.get('claims',()))
        for r in self.routes:
            if r.claim in occupied:
                busy.add(r.key)
                if r.key not in self.pending:
                    reservations[r.stock_key] += r.batch
            e = sites.get(r.target,{})
            have = (e.get(r.slot) or {}).get(r.item,0) if r.slot in e else None
            evidence[r.key] = dict(stock=have, available_at_source=(
                ((sites.get(r.source,{}).get('output') or sites.get(r.source,{}).get('chest') or {})
                .get(r.item,0)) if r.source.name!='mine' else None))
            if r.key not in self.pending:
                continue
            job, start, minimum = self.pending[r.key]
            a = crew[job.agent]
            if have is not None:
                minimum = min(have,minimum)
                self.pending[r.key] = job,start,minimum
            if (a.get('claimed_job') == r.claim or
                    (not a.get('alive') and (a.get('task') or a.get('queue')))):
                reservations[r.stock_key] += job.pickup
                busy.add(r.key)
                if tick-start > max(7200,job.eta*3):
                    idle = a.get('state')=='IDLE' and a.get('queue')==0 and not a.get('task')
                    released = idle and recover and recover(job)
                    evidence[r.key].update(alert='released_stale_claim' if released else 'overdue',
                                           agent=job.agent,elapsed=tick-start,claim=r.claim)
                continue
            # A stock increase is evidence at the sink, never proof of causation.
            del self.pending[r.key]
            event = evidence[r.key]
            event.update(elapsed=tick-start, predicted=job.eta, agent=job.agent)
            if have is not None and (have > minimum or have >= r.high):
                self.failures[r.key] = 0
                event['outcome'] = 'stock_increased'
                self.totals['stock_increased'] += 1
            else:
                self.failures[r.key] += 1
                self.retry[r.key] = tick + 600*self.failures[r.key]
                busy.add(r.key)
                event['outcome'] = 'unverified'
                self.totals['unverified'] += 1

        jobs, reasons = plan(self.routes,self.cfg['surface'],crew,sites,busy,reservations)
        for r in self.routes:
            if self.failures[r.key]>=3:
                reasons[r.key]='retry_limit'
            evidence[r.key]['reason'] = evidence[r.key].get('alert',reasons[r.key])
        self.activity = {k:'idle' if free(a,self.cfg['surface']) else
                         ('busy' if a.get('alive') and a.get('active') else 'unavailable')
                         for k,a in crew.items()}
        for j in jobs:
            r = j.route
            evidence[r.key].update(agent=j.agent,eta=j.eta,slack=j.slack,amount=j.amount,pickup=j.pickup)
            if send is None:
                continue
            if send(j):
                self.pending[r.key] = j,tick,j.before
                self.activity[j.agent]='busy'
                evidence[r.key]['reason']='submitted'
                self.totals['submitted'] += 1
            else:
                evidence[r.key]['reason']='claim_lost'
        return dict(tick=tick,routes=evidence,totals=dict(self.totals),
                    agent_ticks={k:dict(v) for k,v in self.time.items()},
                    production=state.get('production'),power=state.get('power'))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('config',type=Path)
    parser.add_argument('--bridge',required=True)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--build-one',action='store_true',help='allow one new starter pair per receipt')
    parser.add_argument('--survey',action='store_true',help='report current resources and graph only')
    parser.add_argument('--minutes',type=int,default=10,choices=range(1,61),metavar='1..60')
    parser.add_argument('--interval',type=int,default=10,choices=range(2,31),metavar='2..30')
    parser.add_argument('--stop-file', type=Path)
    opt = parser.parse_args()
    cfg = json.loads(opt.config.read_text(encoding='utf-8-sig'))
    shift = Shift(cfg)
    bridge = Bridge(opt.bridge)
    if opt.survey:
        snap = survey(bridge.call,cfg['surface'],cfg['radius'],Site(*cfg['anchor']).pos())
        print(json.dumps(dict(snapshot=snap,projection=project(snap,cfg['expansion']['goals'])),indent=2))
        return
    stop = opt.stop_file or opt.config.with_suffix('.stop')
    end = time.monotonic()+60*opt.minutes
    next_research = 0
    next_expansion = 0
    commissioned = False

    def active():
        return not stop.exists() and time.monotonic() < end

    def send(job):
        return active() and time.monotonic()-start < opt.interval and bridge.dispatch(job,active)

    while active():
        start = time.monotonic()
        s,a,m = bridge.sample(cfg,shift.routes)
        if time.monotonic()-start > opt.interval:
            raise RuntimeError('snapshot too slow')
        decision_start = time.perf_counter_ns()
        row=shift.step(s,a,m,send if opt.apply else None,
                       (lambda job: active() and bridge.recover_idle(job)) if opt.apply else None)
        if row:
            row['plan_and_dispatch_us'] = (time.perf_counter_ns()-decision_start)//1000
            if cfg.get('expansion') and s['tick']>=next_expansion and active():
                progress = grow(bridge.call,cfg,a,opt.config.with_suffix('.build.json'),
                                opt.apply and opt.build_one,active)
                row['expansion'] = progress
                if progress.get('routes') and not commissioned:
                    shift.routes = configure(dict(cfg,routes=cfg['routes']+progress['routes']))
                    commissioned = True
                elif commissioned and not progress.get('routes'):
                    shift.routes = configure(cfg)
                    commissioned = False
                next_expansion = s['tick']+(600 if progress['stage'] in ('submitted','construction') else 3600)
            if cfg.get('research') and s['tick']>=next_research and not s['research'].get('current'):
                labs = [set(e.get('input') or {}) for e in m.values() if e['type']=='lab']
                supplied = set.intersection(*labs) if labs else set()
                row['research'] = advance(bridge.call,cfg['research'],supplied,opt.apply,active)
                next_research = s['tick']+600
            print(json.dumps(row,separators=(',',':')),flush=True)
        if not opt.apply:
            break
        time.sleep(max(0,opt.interval-(time.monotonic()-start)))


if __name__=='__main__':
    main()
