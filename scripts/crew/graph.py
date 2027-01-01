"""Nauvis starter demand graph. Rates are items per game minute."""
from collections import Counter, defaultdict
from fractions import Fraction
from math import ceil

ORE = {'iron-ore','copper-ore','coal','stone'}
PLATES = {'iron-plate':'iron-ore','copper-plate':'copper-ore'}
# Standard early recipes only. The bridge export reports expected amounts for
# random products. Never apply this deterministic calculation to those recipes.
ASSEMBLY = {'iron-gear-wheel','copper-cable','electronic-circuit','transport-belt',
            'inserter','automation-science-pack','logistic-science-pack'}
SUPPORTED = ASSEMBLY | set(PLATES)


def survey(call, surface, radius, center):
    start = call('ping')['tick']
    area = dict(surface=surface,center=center,radius=radius)
    deposits = call('scan_resources',**area,limit=128)
    audit = call('audit_existing_factory',**area)
    recipes = call('export_prototypes',kind='recipes',names=sorted(SUPPORTED))
    rates = call('get_state',surface=surface,items=sorted(SUPPORTED | ORE))
    if not start <= rates['tick'] <= start+300:
        raise RuntimeError('inconsistent survey window')
    return dict(surface=surface,center=center,radius=radius,tick=rates['tick'],start=start,
                deposits=deposits,recipes=recipes,installed=audit.get('recipes') or {},
                production=rates['production'],power=rates['power'])


def requirements(goals, recipes):
    """Topological demand pass. Aggregate consumers before sizing a shared producer."""
    order, seen, stack = [], set(), set()

    def visit(item):
        if item in stack:
            raise ValueError('cycle in selected production route')
        if item in seen:
            return
        if item not in ORE:
            if item not in SUPPORTED or item not in recipes:
                raise ValueError('unsupported item '+item)
            r = recipes[item]
            if len(r['p'])!=1 or r['p'][0][:2]!=['item',item] or r['p'][0][2]<=0 or r.get('pb'):
                raise ValueError('expected single output, unmodified recipe '+item)
            stack.add(item)
            for kind,source,amount in r['i']:
                if kind != 'item' or amount<=0:
                    raise ValueError('expected solid inputs')
                visit(source)
            stack.remove(item)
        seen.add(item)
        order.append(item)

    demand, edges = Counter(), defaultdict(Counter)
    if not goals:
        raise ValueError('missing goals')
    for item,rate in sorted(goals.items()):
        if not 0 < Fraction(str(rate)) <= 100000:
            raise ValueError('invalid target')
        demand[item] = Fraction(str(rate))
        visit(item)
    for item in reversed(order):
        if item in ORE:
            continue
        recipe = recipes[item]
        cycles = demand[item] / Fraction(str(recipe['p'][0][2]))
        for _,source,n in recipe['i']:
            amount = cycles * Fraction(str(n))
            demand[source] += amount
            edges[source][item] += amount
    return demand,edges


def project(snapshot, goals):
    demand, edges = requirements(goals,snapshot['recipes'])
    deposits = snapshot['deposits']
    resources = Counter()
    for patch in deposits['clusters']:
        resources[patch['resource']] += patch['amount']
    nodes = {}
    for item,rate in sorted(demand.items()):
        recipe = snapshot['recipes'].get(item)
        output = Fraction(str(recipe['p'][0][2])) if recipe else Fraction(1)
        rec = snapshot['installed'].get(item if recipe else 'mine:'+item,{})
        # The audit rounds total crafts/sec to three decimals. Carry its uncertainty.
        capacity = Fraction(str(rec.get('crafts_per_s',0))) * 60 * output
        uncertainty = Fraction(3,100)*output if rec else Fraction()
        gap = max(0,rate-capacity-uncertainty)
        if not recipe:
            machine,per_machine,footprint = 'burner-mining-drill',Fraction(15),4
        elif item in PLATES:
            machine,per_machine,footprint = 'stone-furnace',60*output/Fraction(str(recipe['t'])),4
        else:
            machine,per_machine,footprint = 'assembling-machine-1',30*output/Fraction(str(recipe['t'])),9
        additional = ceil(gap/per_machine)
        status = rec.get('status') or {}
        state = 'check_connectivity'
        if not recipe and not resources[item]:
            state = 'survey_more'
        elif recipe and not recipe.get('e'):
            state = 'research'
        elif additional:
            state = 'capacity_gap'
        elif status.get('blocked') or status.get('starved') or status.get('power'):
            state = 'inspect_flow'
        nodes[item]=dict(required=float(rate),nominal=float(capacity),
            measured=snapshot['production'].get(item),installed=rec.get('machines',0),status=status,
            machine=machine,additional=additional,machine_tiles=additional*footprint,state=state,
            consumers={k:float(v) for k,v in sorted(edges[item].items())})
    return dict(goals=goals,resources=dict(sorted(resources.items())),
                truncated=deposits['total_clusters']>len(deposits['clusters']),
                nodes=nodes,minimum_new_machine_tiles=sum(n['machine_tiles'] for n in nodes.values()))
