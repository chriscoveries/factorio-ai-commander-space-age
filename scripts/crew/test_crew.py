"""Run with python scripts/crew/test_crew.py. Does not connect to a game."""
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
from bridge import Bridge
from expand import grow
from footprint import clearance, layout, sites, submit, preview
from graph import project, requirements
from policy import Route, Site, plan
from research import choose
from run import Shift, configure
from supervisor import Supervisor

HOME = Site('crash-site-spaceship',0,0)
SRC = Site('mine',10,10)
TARGET = Site('boiler',20,20)


def worker(**changes):
    return dict(dict(active=True,alive=True,state='IDLE',queue=0,busy=False,inv={},
                     surface='nauvis',empty_slots=5,pos={'x':0,'y':0}),**changes)


def config():
    return dict(agents={'a':'A'},surface='nauvis',anchor=list(HOME),radius=90,
        routes=[dict(key='heat',source=list(SRC),target=list(TARGET),item='coal',slot='fuel',
                     low=3,high=30,rate=15)])


def make_recipe(item,parts,qty=1,t=.5):
    return dict(i=[['item',source,n] for source,n in parts.items()],p=[['item',item,qty]],e=True,t=t)


class Scheduling(unittest.TestCase):
    def setUp(self):
        self.routes=configure(config())
        self.obs={TARGET:{'fuel':{}}}

    def select(self,crew,**kwargs):
        return plan(self.routes,'nauvis',crew,self.obs,**kwargs)[0]

    def test_respects_existing_work(self):
        for changes in [dict(alive=False),dict(active=False),dict(state='COMBAT'),dict(queue=1),
                        dict(task='mine'),dict(busy=True),dict(claimed_job='other'),
                        dict(surface='gleba'),dict(empty_slots=0)]:
            self.assertFalse(self.select({'a':worker(**changes)}))
        self.assertFalse(self.select({'a':worker()},busy=['heat']))

    def test_carrier_beats_mining_and_order_is_stable(self):
        a,b=worker(),worker(inv={'coal':10})
        self.assertEqual(self.select({'a':a,'b':b})[0].agent,'b')
        self.assertEqual(self.select({'b':b,'a':a})[0].pickup,0)
        self.assertEqual(self.select({'b':a,'a':a})[0].agent,'a')

    def test_short_slack_starts_before_floor(self):
        self.obs[TARGET]['fuel']={'coal':10}
        self.assertEqual(self.select({'a':worker()})[0].pickup,20)
        self.obs[TARGET]['fuel']={'coal':29}
        self.assertFalse(self.select({'a':worker()}))
        self.obs[TARGET]['fuel']={'wood':3}
        self.assertFalse(self.select({'a':worker()}))

    def test_partial_stock_and_in_transit(self):
        src=Site('stone-furnace',5,10)
        self.routes=[Route(str(i),'iron-plate',src,Site('wooden-chest',i,20),'chest',
                           3,12,batch=12,keep=4) for i in range(2)]
        self.obs={r.target:{'chest':{}} for r in self.routes}
        self.obs[src]={'output':{'iron-plate':24}}
        jobs=self.select({'a':worker(),'b':worker()},reserved={(src,'iron-plate'):2})
        self.assertEqual(sorted(j.pickup for j in jobs),[6,12])
        self.assertEqual(len({j.agent for j in jobs}),2)

    def test_claim_lives_until_terminal_step(self):
        bridge=Bridge(sys.executable)
        bridge.call=Mock(side_effect=[{'claimed':True},{'queued':'mine'},{'queued':'put'}])
        job=self.select({'a':worker()})[0]
        self.assertTrue(bridge.dispatch(job))
        calls=bridge.call.call_args_list
        self.assertTrue(calls[0].kwargs['require_idle'])
        self.assertNotIn('claim_job_id',calls[1].kwargs['params'])
        self.assertEqual(calls[2].kwargs['params']['claim_job_id'],job.route.claim)
        self.assertTrue(calls[2].kwargs['params']['fill_to'])
        self.assertAlmostEqual(calls[2].kwargs['params']['search_radius'],.25)

    def test_claim_denied(self):
        bridge=Bridge(sys.executable)
        bridge.call=Mock(return_value={'claimed':False})
        self.assertFalse(bridge.dispatch(self.select({'a':worker()})[0]))
        self.assertEqual(bridge.call.call_count,1)

    def test_stop_between_pickup_and_drop(self):
        b=Bridge(sys.executable)
        b.call=Mock(side_effect=[{'claimed':True},{'queued':'mine'},{'released':True}])
        job=self.select({'a':worker()})[0]
        self.assertFalse(b.dispatch(job,Mock(side_effect=[True,False])))
        self.assertEqual(b.call.call_args.args,('agent_release',))
        self.assertEqual(b.call.call_count,3)

    def test_no_release_during_inflight_work(self):
        b=Bridge(sys.executable)
        job=self.select({'a':worker()})[0]
        for changes in [dict(task='put'),dict(queue=1),dict(state='WALKING'),dict(claimed_job='other')]:
            s=worker(claimed_job=job.route.claim)
            s.update(changes)
            b.call=Mock(return_value=s)
            self.assertFalse(b.recover_idle(job))
            self.assertEqual(b.call.call_count,1)
        b.call=Mock(side_effect=[worker(claimed_job=job.route.claim),dict(released=True)])
        self.assertTrue(b.recover_idle(job))

    def test_queue_error_releases_own_claim(self):
        bridge=Bridge(sys.executable)
        bridge.call=Mock(side_effect=[{'claimed':True},TimeoutError(),{}])
        with self.assertRaises(TimeoutError):
            bridge.dispatch(self.select({'a':worker()})[0])
        self.assertEqual(bridge.call.call_args.args,('agent_release',))
        self.assertEqual(bridge.call.call_args.kwargs['job_id'],self.routes[0].claim)

    def test_verify_one_dispatch_and_timeline(self):
        shift=Shift(config())
        send=Mock(return_value=True)
        def step(tick,**changes):
            return shift.step({'tick':tick},{'a':worker(**changes)},self.obs,send)
        step(40)
        self.assertIsNone(step(40))
        step(100,busy=True,claimed_job=self.routes[0].claim)
        self.obs[TARGET]['fuel']={'coal':20}
        self.assertEqual(step(200)['routes']['heat']['outcome'],'stock_increased')
        self.assertEqual(send.call_count,1)
        self.assertEqual(shift.time['a']['busy'],160)
        with self.assertRaises(RuntimeError):
            step(1)

    def test_retry_limit(self):
        shift=Shift(config())
        send=Mock(return_value=True)
        for i in range(12):
            shift.step({'tick':i*1000},{'a':worker()},self.obs,send)
        self.assertEqual(send.call_count,3)
        self.assertEqual(shift.totals['unverified'],3)

    def test_reject_duplicate_target(self):
        cfg=config()
        cfg['routes'].append(dict(cfg['routes'][0],key='other'))
        with self.assertRaises(ValueError):
            configure(cfg)


class Graph(unittest.TestCase):
    def test_simultaneous_consumers(self):
        names=['automation-science-pack','logistic-science-pack','transport-belt','inserter',
               'iron-gear-wheel','electronic-circuit','copper-cable','copper-plate','iron-plate']
        red,green,belt,arm,gear,circuit,wire,cu,fe=names
        parts=[{gear:1,cu:1},{belt:1,arm:1},{fe:1,gear:1},{fe:1,gear:1,circuit:1},
               {fe:2},{fe:1,wire:3},{cu:1},{'copper-ore':1},{'iron-ore':1}]
        recipes={k:make_recipe(k,v,2 if k in (belt,wire) else 1) for k,v in zip(names,parts)}
        d,edges=requirements({red:12,green:12},recipes)
        self.assertEqual((d[fe],d[cu],d[gear]),(90,30,30))
        self.assertEqual(sum(edges[fe].values()),90)
        self.assertEqual(requirements({red:24,green:24,fe:5},recipes)[0]['iron-ore'],185)

    def test_cycle_rejected(self):
        with self.assertRaises(ValueError):
            requirements({'iron-plate':1},{'iron-plate':make_recipe('iron-plate',{'iron-plate':1})})

    def test_credit_existing_instead_of_low_measured_output(self):
        snapshot=dict(recipes={'iron-plate':make_recipe('iron-plate',{'iron-ore':1},t=3.2)},
            deposits=dict(clusters=[dict(resource='iron-ore',amount=600)],total_clusters=1),
            installed={'iron-plate':dict(crafts_per_s=.312,machines=1,status={'starved':1})},
            production={'iron-plate':{'made':0,'used':0}})
        report=project(snapshot,{'iron-plate':18.75})
        self.assertEqual(report['nodes']['iron-plate']['additional'],0)
        self.assertEqual(report['nodes']['iron-plate']['state'],'inspect_flow')
        self.assertEqual(report['minimum_new_machine_tiles'],8)

    def test_ore_and_footprint(self):
        tiles=[dict(x=x+.5,y=y+.5,name='copper-ore',amount=50) for x in (-2,-1) for y in (1,2)]
        self.assertEqual(sites(tiles,'copper-ore',HOME.pos())[0][2:],(-1,2))
        self.assertFalse(sites(tiles[:-1],'copper-ore',HOME.pos()))
        self.assertFalse(sites(tiles+[dict(x=-.5,y=3.5,name='stone',amount=20)],'copper-ore',HOME.pos()))
        self.assertEqual(len(clearance(-1,2)),16)

    def test_dry_ring_never_placed(self):
        for conflict in [False,True]:
            calls=[]
            def rpc(cmd,**p):
                calls.append((cmd,p))
                if cmd=='agent_claim': return {'claimed':True}
                if cmd=='control_agent':return {'surface':'nauvis','claimed_job':'crew:site:nauvis:1:2'}
                if cmd=='check_placement':
                    n=len(p['entities'])
                    return {'preflight':{'ok':n-int(conflict and n==16)}}
                if cmd=='build':return {'accepted':True}
            res=submit(rpc,dict(at=[1,2],surface='nauvis',agent='a'))
            self.assertEqual(res['accepted'],not conflict)
            self.assertEqual(calls[-1][0],'agent_release')
            self.assertEqual([p['entities'] for cmd,p in calls if cmd=='build'],
                             [] if conflict else [layout(1,2)])

    def test_interrupted_build_never_blindly_repeated(self):
        cfg=dict(config(),expansion=dict(builder='a',coal_source=list(SRC)))
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'receipt.json'
            path.write_text(json.dumps(dict(config=cfg,candidate={})))
            rpc=Mock()
            self.assertEqual(grow(rpc,cfg,{},path,True)['stage'],'reconcile_submission')
            rpc.assert_not_called()

    def test_output_is_verified_from_a_change_and_triggers_replan(self):
        cfg=dict(config(),expansion=dict(builder='a',coal_source=list(SRC),goals={'coal':10}))
        shift=Shift(cfg)
        supervisor=Supervisor(cfg,None)
        furnace=Site('stone-furnace',2,2)
        sites_now={furnace:dict(type='furnace',output={'iron-plate':3})}
        route=dict(key='plates',item='iron-plate',source=list(furnace),target=list(HOME),
                   slot='chest',low=30,high=100)
        snap=dict(tick=100,recipes={},installed={},production={},
                  deposits=dict(total_clusters=0,clusters=[]))
        def observe(tick):
            return supervisor.tick(None,shift,dict(tick=tick),{},sites_now,True,False,lambda:True)
        with patch('supervisor.grow',return_value=dict(stage='stock_present',routes=[route])), \
             patch('supervisor.survey',return_value=snap) as survey_mock:
            self.assertFalse(observe(100)['cell']['increase_observed'])
            self.assertEqual(len(shift.routes),2)
            self.assertEqual(observe(200)['cell']['state'],'no_net_change')
            sites_now[furnace]['output']['iron-plate']=6
            result=observe(400)
            self.assertTrue(result['cell']['increase_observed'])
            self.assertIn('replan',result)
            self.assertEqual(survey_mock.call_count,2)
            sites_now[furnace]['output']['iron-plate']=100
            self.assertEqual(observe(600)['cell']['state'],'output_full')
            self.assertNotIn('replan',observe(700))

    def test_research_never_displaces_a_queue(self):
        tech={'next':dict(i=[['red',1],['green',1]])}
        status=dict(available=['next'])
        self.assertIsNone(choose(status,tech,['red'],['next']))
        self.assertIsNone(choose(dict(status,queue=['other']),tech,['red','green'],['next']))
        self.assertEqual(choose(status,tech,['red','green'],['next']),'next')

    def test_no_pair_if_only_one_constraint_is_binding(self):
        graph={'nodes':{'iron-ore':{'state':'capacity_gap'},'iron-plate':{'state':'inspect_flow'}}}
        rpc=Mock()
        self.assertIsNone(preview(rpc,{'surface':'nauvis'},graph,'a',HOME.pos()))
        rpc.assert_not_called()

    def test_survey_to_output_with_restart(self):
        cfg=dict(config(),expansion=dict(builder='a',coal_source=list(SRC),goals={'iron-plate':15}))
        snap=dict(surface='nauvis',tick=100,installed={},production={},power={},
                  recipes={'iron-plate':make_recipe('iron-plate',{'iron-ore':1},t=3.2)},
                  deposits=dict(total_clusters=1,clusters=[dict(resource='iron-ore',box=[0,0,8,8],amount=80)]))
        built=[]
        def call(cmd,**p):
            if cmd=='resource_entities':
                return {'entities':[dict(name='iron-ore',x=x+.5,y=y+.5,amount=20)
                                    for x in (2,3) for y in (2,3)] if 'name' not in p else [{'name':'coal'}]}
            if cmd=='check_placement':
                return dict(preflight={'ok':len(p['entities'])},need={'stone-furnace':1,'burner-mining-drill':1})
            if cmd=='get_config':return dict(allow_cheats=False,free_materials=False)
            if cmd=='ping':return dict(players=1,tick=105)
            if cmd=='agent_claim':return {'claimed':True}
            if cmd=='agent_release':return {}
            if cmd=='control_agent':return dict(surface='nauvis',claimed_job='crew:site:nauvis:3:3')
            if cmd=='build':
                built.append(p)
                return dict(accepted=True,job=6)
            if cmd=='job_status':
                return dict(state='done',label=built[0]['label'],agent='a',counts={'done':2},created_tick=110)
            if cmd=='inspect_entities':
                return {'entities':[dict(e,output={'iron-plate':2}) for e in built[0]['entities']]}
            self.fail(cmd)
        with TemporaryDirectory() as tmp, patch('expand.survey',return_value=snap):
            ledger=Path(tmp)/'receipt.json'
            self.assertEqual(grow(call,cfg,{'a':worker()},ledger,False)['stage'],'preview')
            self.assertFalse(ledger.exists())
            self.assertEqual(grow(call,cfg,{'a':worker()},ledger,True)['stage'],'submitted')
            result=grow(call,cfg,{'a':worker()},ledger,True)
            self.assertEqual(result['stage'],'stock_present')
            self.assertEqual(len(built),1)
            self.assertEqual(len(configure(dict(cfg,routes=cfg['routes']+result['routes']))),4)


if __name__=='__main__':
    unittest.main()
