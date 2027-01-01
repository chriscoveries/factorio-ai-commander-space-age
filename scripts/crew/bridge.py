"""Local bridge adapter. No RCON credentials or player data in plans."""
import json
import subprocess
from pathlib import Path

from policy import Site


class Bridge:
    def __init__(self, exe):
        self.exe = Path(exe).resolve(strict=True)

    def call(self, command, **args):
        result = subprocess.run([self.exe, 'call', command, json.dumps(args,separators=(',',':'))],
            cwd=self.exe.parent, encoding='utf8', capture_output=True, timeout=8, check=True,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        data = json.loads(result.stdout)
        if isinstance(data,dict) and data.get('error'):
            raise RuntimeError(f'{command} rejected')
        return data

    def sample(self, cfg, routes):
        surface = cfg['surface']
        names = {site.name for r in routes for site in (r.source, r.target)} - {'mine'}
        names.add(cfg['anchor'][0])
        if cfg.get('research'):
            names.add('lab')
        scan = self.call('inspect_entities',surface=surface,position=Site(*cfg['anchor']).pos(),
                         names=sorted(names),radius=cfg['radius'],limit=500)
        if scan['total'] >= 500:
            raise RuntimeError('incomplete inventory scan')
        sites = {Site(e['name'],e['x'],e['y']):e for e in scan['entities']}
        if Site(*cfg['anchor']) not in sites:
            raise RuntimeError('anchor missing')
        s = self.call('get_state', surface=surface,items=sorted({r.item for r in routes}))
        if s.get('players') != 1 or s.get('surface') != surface:
            raise RuntimeError('expected one player and configured surface')
        s['claims'] = [a['claimed_job'] for a in s['agents'] if a.get('claimed_job')]
        crew = {a['id']:a for a in s['agents'] if a['id'] in cfg['agents']}
        if set(crew)!=set(cfg['agents']) or any(
            a.get('name')!=cfg['agents'][k] or a.get('surface')!=surface for k,a in crew.items()):
            raise RuntimeError('crew mismatch')
        for agent,a in crew.items():
            if len(a.get('inv') or {}) >= 10 and a.get('alive'):
                a['inv'] = self.call('control_agent',id=agent,action='inventory')['items']
        return s,crew,sites

    def recover_idle(self, job):
        """Drop only our specific stale claim after a fresh empty-queue check."""
        status = self.call('control_agent',id=job.agent,action='status')
        if (status.get('claimed_job')!=job.route.claim or status.get('task')
                or status.get('queue')!=0 or status.get('state')!='IDLE'):
            return False
        return bool(self.call('agent_release',id=job.agent,job_id=job.route.claim).get('released'))

    def dispatch(self, job, active=lambda: True):
        r, agent = job.route, job.agent
        if not self.call('agent_claim', id=agent,job_id=r.claim,require_idle=True).get('claimed'):
            return False
        def order(action, **params):
            out = self.call('control_agent',id=agent,action=action,params=params)
            if out.get('queued')!=action:
                raise RuntimeError('queue not confirmed')
        try:
            # Only the terminal task releases the shared claim. Lua continues
            # with put even on an empty pickup. Verify the sink next cycle.
            if not active():
                self.call('agent_release',id=agent,job_id=r.claim)
                return False
            if job.pickup:
                if r.source.name == 'mine':
                    order('mine',resource=r.item,position=r.source.pos(),radius=r.radius,
                          count=job.pickup,until_item=r.item,until_count=job.pickup)
                else:
                    order('collect',entity_name=r.source.name,position=r.source.pos(),radius=.25,
                          slot='output',items={r.item:job.pickup},keep_min=r.keep)
            if not active():
                self.call('agent_release',id=agent,job_id=r.claim)
                return False
            order('put',entity_name=r.target.name,position=r.target.pos(),search_radius=.25,
                  slot=r.slot,items={r.item:min(r.high,job.before+job.amount)},fill_to=True,
                  claim_job_id=r.claim)
        except Exception:
            # Never clear a worker's queue or retry an ambiguous write.
            self.call('agent_release', id=agent, job_id=r.claim)
            raise
        return True
