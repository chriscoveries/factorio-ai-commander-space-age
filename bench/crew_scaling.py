"""Replay the actual dispatch policy with a configurable crew. No game or bridge."""
import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'/'crew'))
from policy import Route, Site, plan


def example():
    # Fixed hypothetical demand. Inventory, walk times and consumption are model inputs.
    return [
        Route(k,item,Site('mine',x,0),Site('buffer',40,y),'chest',
              low=5,high=40,rate=rate,priority=p,batch=20,mine_ticks=120)
        for k,item,x,y,rate,p in [
            ('energy','coal',-16,30,16,0), ('smelting','iron-ore',-35,8,20,1),
            ('wire','copper-ore',-24,-12,12,1), ('masonry','stone',-20,-25,8,2)]]


def replay(n, predictive=True, horizon=36000, interval=300, delay=0):
    routes = example()
    crew = {str(i):dict(alive=True,active=True,state='IDLE',surface='nauvis',queue=0,
                        busy=False,empty_slots=5,inv={},pos=dict(x=0,y=0)) for i in range(n)}
    sites = {r.target:{r.slot:{r.item:20}} for r in routes}
    trips, busy, shortages = {}, Counter(), Counter()
    completed = 0
    # The simulator owns time and stock. The controller sees only today's observation.
    for t in range(horizon):
        for key in list(trips):
            end,j = trips[key]
            if t < end:
                continue
            r = j.route
            stock = sites[r.target][r.slot]
            stock[r.item] = min(r.high,stock[r.item]+j.amount)
            crew[j.agent].update(pos=r.target.pos(),busy=False)
            completed += 1
            del trips[key]
        for r in routes:
            if (t+1)*r.rate//3600 != t*r.rate//3600:
                stock = sites[r.target][r.slot]
                if stock[r.item]:
                    stock[r.item] -= 1
                else:
                    shortages[r.key] += 1
        if t % interval == 0:
            # Same dispatch logic, same observations. Disable forecasting for the baseline.
            candidates = [r for r in routes if predictive or sites[r.target][r.slot][r.item] <= r.low]
            orders,_ = plan(candidates,'nauvis',crew,sites,trips)
            for job in orders:
                crew[job.agent]['busy'] = True
                trips[job.route.key] = t + delay + job.eta,job
                busy[job.agent] += min(horizon-t,delay+job.eta)
    return dict(crew=n,policy='projected' if predictive else 'threshold',decision_delay=delay,
                deliveries=completed,unserved=sum(shortages.values()),
                busy_ticks=sum(busy.values()),available_ticks=n*horizon)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--seconds',type=int,default=600)
    args=parser.parse_args()
    output=csv.DictWriter(sys.stdout,fieldnames=list(replay(1,horizon=1)),lineterminator='\n')
    output.writeheader()
    for n in range(1,6):
        for forecasting,delay in [(False,0),(True,0),(True,900)]:
            output.writerow(replay(n,forecasting,horizon=args.seconds*60,delay=delay))
