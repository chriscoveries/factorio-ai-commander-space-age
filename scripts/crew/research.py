"""Select affordable research from explicit expansion goals. Append only."""


def choose(status, technologies, supplied, priorities):
    if status.get('current') or status.get('queue'):
        return None
    for name in priorities:
        if name not in status.get('available', ()):
            continue
        tech = technologies.get(name) or {}
        needed = {pack for pack,count in tech.get('i',()) if count>0}
        if needed and needed <= set(supplied) and not tech.get('r'):
            return name
    return None


def advance(call, priorities, supplied, apply=False, active=lambda: True):
    techs = call('export_prototypes',kind='technologies',names=priorities)
    name = choose(call('research_status'),techs,supplied,priorities)
    if name and apply and active():
        call('set_research',mode='append',tech=name)
        state = call('research_status')
        return dict(selected=name,current=state.get('current'),queue=state.get('queue'))
    return dict(selected=name)
