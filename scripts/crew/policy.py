"""Deterministic delivery scheduling. All times are game ticks. No bridge I/O."""
from dataclasses import dataclass
from math import ceil, hypot, isfinite
from typing import NamedTuple


class Site(NamedTuple):
    name: str
    x: float
    y: float

    def pos(self):
        return dict(x=self.x, y=self.y)


@dataclass(frozen=True)
class Route:
    key: str
    item: str
    source: Site
    target: Site
    slot: str
    low: int
    high: int
    rate: int = 0           # expected consumption per game minute
    priority: int = 2
    batch: int = 20
    keep: int = 0
    radius: int = 8
    mine_ticks: int = 120
    margin: int = 600

    def __post_init__(self):
        for site in (self.source, self.target):
            if not site.name or not all(isfinite(x) and abs(x) < 1_000_000 for x in site[1:]):
                raise ValueError('invalid site')
        if self.source == self.target or self.slot not in ('chest','input','fuel'):
            raise ValueError('invalid transfer')
        for n in (self.low,self.high,self.batch,self.keep,self.priority,self.rate,
                  self.radius,self.mine_ticks,self.margin):
            if type(n) is not int or not 0 <= n <= 100000:
                raise ValueError('expected nonnegative integers')
        if not self.item or not 0 <= self.low < self.high <= 200 or not 1 <= self.batch <= self.high:
            raise ValueError('invalid inventory thresholds')
        if self.source.name == 'mine':
            if self.item not in ('coal','iron-ore','copper-ore','stone') or not 1 <= self.radius <= 32:
                raise ValueError('expected local solid resource patch')

    @property
    def stock_key(self):
        return self.source, self.item

    @property
    def claim(self):
        return f'crew:{self.target.name}:{self.target.x:.10g}:{self.target.y:.10g}:{self.slot}:{self.item}'


@dataclass(frozen=True)
class Offer:
    route: Route
    agent: str
    before: int
    pickup: int
    amount: int
    eta: int
    slack: int


def free(a, surface):
    return (a.get('active') is True and a.get('alive') is True and a.get('surface') == surface
            and a.get('busy') is False and a.get('state') == 'IDLE' and a.get('queue') == 0
            and not a.get('claimed_job') and not a.get('task') and bool(a.get('pos')))


def travel(a, b):
    # Conservative planning estimate in ticks, not a pathfinder.
    return ceil(hypot(a['x']-b['x'], a['y']-b['y']) * 8)


def offer(r, agent, a, have, supply):
    held = (a.get('inv') or {}).get(r.item, 0)
    qty = min(r.high-have, r.batch)
    dest = r.target.pos()
    # An immediately available load can avert a stockout before a full trip.
    if held:
        qty = min(qty, held)
        pickup = 0
        eta = travel(a['pos'],dest) + 30
    else:
        if a.get('empty_slots',0) < 1:
            return None
        src = r.source.pos()
        if r.source.name != 'mine':
            qty = min(qty, max(0, supply-r.keep))
        if qty <= 0:
            return None
        pickup = qty
        eta = travel(a['pos'],src) + travel(src,dest) + 60
        if r.source.name == 'mine':
            eta += qty*r.mine_ticks
    if have == 0:
        slack = -eta
    elif r.rate:
        slack = have * 3600 // r.rate - eta
    else:
        slack = 10**12
    return Offer(r,agent,have,pickup,qty,eta,slack)


def plan(routes, surface, crew, sites, busy=(), reserved=None):
    """Assign by urgency, reserving one engineer, sink and source quantity at a time."""
    idle = {k:a for k,a in crew.items() if free(a,surface)}
    held = dict(reserved or {})
    reasons, selected = {}, []
    pending = {}
    for r in routes:
        if r.key in busy:
            reasons[r.key] = 'in_flight_or_cooldown'
            continue
        e = sites.get(r.target)
        if not e or r.slot not in e:
            reasons[r.key] = 'target_missing'
            continue
        items = e[r.slot] or {}
        have = items.get(r.item,0)
        if have >= r.high:
            reasons[r.key] = 'at_target'
            continue
        if r.slot == 'fuel' and set(items)-{r.item}:
            reasons[r.key] = 'other_fuel'
            continue
        pending[r.key] = (r,have)
    while pending and idle:
        choices = []
        for key,(r,have) in pending.items():
            source = sites.get(r.source,{})
            stock = source.get('output') if 'output' in source else source.get('chest')
            # The bridge's keep_min applies to the entire inventory. Only use
            # single-product sources when promising that a reserve survives.
            available = (stock or {}).get(r.item,0) - held.get(r.stock_key,0)
            if r.keep and set(stock or {})-{r.item}:
                available = 0
            offers = [o for name,a in idle.items() if (o := offer(r,name,a,have,available))]
            if not offers:
                reasons[key] = 'no_supply_or_space'
                continue
            best = min(offers,key=lambda o:(o.eta, -o.amount, o.agent))
            if have > r.low and best.slack > r.margin:
                reasons[key] = 'above_trigger'
                continue
            rank = (r.priority, 0 if not have else 1, best.slack if have else 0, best.eta, key)
            choices.append((rank,best))
        if not choices:
            break
        _,job = min(choices,key=lambda pair:pair[0])
        r = job.route
        selected.append(job)
        del pending[r.key], idle[job.agent]
        reasons[r.key] = 'ready'
        held[r.stock_key] = held.get(r.stock_key,0) + job.pickup
    for key in pending:
        reasons.setdefault(key,'no_free_engineer')
    return selected, reasons
