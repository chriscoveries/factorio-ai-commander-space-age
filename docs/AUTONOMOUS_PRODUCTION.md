# A reproducible early production route

## What would count as success?

Start from a partially built Nauvis factory in character mode. Let Commander adopt a ship depot, choose research inside the selected route, restore power if needed and get the labs consuming logistic science. A useful first checkpoint is at least five green packs consumed per minute over 3,600 consecutive game ticks. Both the target and observation window are proposed benchmark parameters. Measure the time to reach this condition, the number of model calls and the number of player interventions. Idle time alone is a poor score. An engineer who waits for a working line can be making the correct choice.

## Offline experiment

The collector must establish a continuous window using game ticks. Reset it on missing observations, a save change, backwards ticks, or a failed supply condition. Require red supply, an unlocked green recipe, a green producer and measured research progress on a technology that consumes green packs. Only set `green_research_advanced` after a progress increase on that technology or a matching completion event in the window. Count green packs made and used over the same interval. A shrinking stockpile cannot satisfy the checkpoint. Aggregate statistics alone cannot establish which line supplied a lab.

Record the save identity, starting tick, settings, game and bridge versions, and ordered event ticks independently of the consumable bridge queue. A model call count must come from the component making the requests. Treat a missing counter as unknown. Mark preexisting milestones as observed at startup if their original ticks are unavailable.

Run `python bench/production-route.py` and `python bench/production-route.py --test`. The program ranks candidate goals from an example observation. It has no game connection. Passing a JSON file supplies a complete alternate snapshot using the fields of `Snapshot`. The replay test provides a sequence of observations, including a delayed power upgrade and a player-built line. It does not simulate production or measure a real completion time.

The example has a supplied red lab, no queued research, existing belts and inserters, no observed green producer and 100 kW of spare power. The 250 kW forecast is illustrative. A live planner must estimate incremental load from its selected machines and reserve, check recipe unlocks and distinguish a deliberately paused queue from an empty queue. Only pass available technologies whose prerequisites, pack supply and relevance to the route have been verified. The alphabetical tie-breaker is for reproducibility.

| Observation | Local decision | Evidence required to advance |
| --- | --- | --- |
| Red packs buffered and queue empty | Resolve a reachable research target | Research starts or the player pauses the route |
| Planned load exceeds reserve | Inspect fuel, steam and generator capacity | Supply meets forecast under load |
| Green recipe available and inputs present | Reuse an existing producer or plan the missing line | A working machine produces packs |
| Packs exist but consumption is low | Check the path to labs and research demand | Lab consumption reaches the checkpoint |

## Proposed Commander integration

1. A route owns the objective. It may originate new production goals inside its configured area and resource budget. Never replace a player research queue, repurpose an unassigned player machine or dismantle a player build. Recheck the world before constructing. Use the existing build mode, inventory and placement rules.
2. The resident worker ranks independent goals. Each ready job has prerequisites, a district, reserved items, an owner, a deadline and an observable completion condition. Claim through the existing job mechanism. A delayed power job need not stop an independent supply diagnosis.
3. Reserve inventory once across depot and in-transit stock. Send construction through existing plan validation. Retry unchanged failures a bounded number of times. Release claims when a worker disappears and replan from observed facts after a save reload.
4. Reevaluate on job completion, a meaningful stock change, power loss or a periodic progress check. Keep routine decisions local. Only escalate when no permitted alternative remains, or a decision exceeds the route's area, budget or permissions.
5. Keep a compact trace of game tick, goal, owner, reason, outcome, model calls and intervention count. Compare repeated runs from the same save and game settings. Report provisional throughput separately from sustained consumption.

The initial experiment covers goal selection. Live scheduling, reservations, research changes and construction are future work. The first integration test should run this policy in observation mode beside a real save and compare each suggestion with what was already built.
