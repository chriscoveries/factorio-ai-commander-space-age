# Local crew experiment

This optional Python 3.10+ client uses the existing Commander bridge. It can run while a single-player Nauvis game is open. No packages, external inference, mod change or daemon are required. The normal Commander startup is unchanged.

The experiment connects a production goal to one real expansion and a recurring work queue. It covers early solid items, direct-feed iron and copper pairs and a finite list of research priorities. Larger factory planning, belt routing, arbitrary blueprints and repeated construction are future work.

## Start with a preview

Run from the repository root. Use the path to your installed fai-rcon executable. Make a separate configuration for the save, based on [example.json](example.json). The example uses fictitious locations and names.

```sh
python scripts/crew/test_crew.py
python bench/crew_scaling.py
python scripts/crew/run.py shift.json --bridge /path/to/fai-rcon --survey
python scripts/crew/run.py shift.json --bridge /path/to/fai-rcon
```

The survey reads resource totals, machine capacity, production rates and power for a goal. Plain preview also validates the local roster and anchor, matches ready deliveries, checks eligible research and probes a possible layout. Neither mode orders work.

```sh
python scripts/crew/run.py shift.json --bridge /path/to/fai-rcon --apply --minutes 10
```

With **--apply**, the shift sends normal character orders and may append one configured available technology at a time when there is no active or queued research and all observed labs have the required packs. Omit research to disable it. Add **--build-one** only when ready to spend the builder's existing drill and furnace on one new pair. Supply the expansion object for construction or survey. Omitting expansion runs just the configured routes and optional research.

Stop with Ctrl+C or create `shift.stop` beside `shift.json`. The controller preserves existing in-game orders. The stop file must be absent to start another shift. Duration defaults to ten wall minutes. Choose either `--minutes 1..60` or `--session` to continue while the current game is connected. No startup service is installed. Paused game ticks generate no additional work after the initial sample. New orders stop on clock rollback, a large tick gap, a roster or anchor mismatch, loss of connection or process exit. The bridge has no unique save ID here. Stop before changing saves. Run one writer per save and keep the JSONL log private.

## Constraints and units

- The declared roster maps bridge IDs to exact display names. Only active, alive, idle, unclaimed workers on the named surface qualify. Keep all routes in the inspected region. Coordinates explicitly delegate access to matching machines, inventories, worker items and mine areas. Use only authorized sites and normal-quality materials. The bridge inventory summary combines qualities. Position checks cannot detect a same-name replacement on the same tile.
- A route moves one item from a patch named `mine`, a single-output machine or a chest to an exact target. Use slot `fuel`, `input` or `chest`. The bridge runs a pickup followed by a capped delivery. Any existing carried quantity can go straight to the sink. Low and high are inventory levels. Batch limits one order. Keep withholds source stock. Stock is reserved inside one shift. Player activity or other clients can change it concurrently.
- Lower priorities run first. Within each priority, handle empty sinks, then rank by remaining time minus response time. A positive integer rate is expected consumption per game minute. Estimate depletion as stock × 3600 / rate ticks. Travel uses eight ticks per tile plus handling. Mining defaults to 120 ticks per item. Start when stock reaches low or estimated slack reaches the margin (default 600 ticks). These are planning estimates. A claim stays attached to the final put. Three unverified attempts suspend that route for the shift. A stock increase is a useful signal, but it cannot attribute the change to a particular worker.
- A snapshot reports sampled activity in agent-ticks. Busy includes other work. Plan and dispatch time includes bridge round trips. The graph propagates simultaneous demand backwards, counting shared inputs once and accounting for batch yields. It uses per-recipe nominal craft rates with a rounding tolerance and compares these separately with surface-wide one-minute flows. Patch totals cover the scanned area only. They are reserves, not a delivery rate.
- New footprint estimates assume assembling machine 1, stone furnaces and burner drills. Machine tile counts exclude logistics, fuel and power. Only the direct-feed template has a physical placement probe. It needs a 2×2 ore patch and a 2×2 adjoining clear furnace site. A one-tile perimeter adds 16 clearance tiles. Probes are dry runs. The controller never submits the perimeter as construction. It does not guarantee a walkable path from the builder or reserve that area against later changes.

## Recovery and evidence

The local supervisor follows the receipt from submission through completion, adds the supply edges, and records output changes on each observation. Starting with a full buffer cannot establish ongoing production. An observed increase triggers a fresh resource survey and demand calculation. The supervisor repeats this calculation every game minute while the cell is present. A constant output may hide simultaneous production and consumption. The log distinguishes a full buffer from a rising count. A forecast indicates what is missing and grants no additional construction authority.

One construction receipt per configuration limits expansion. Before submitting the pair, the controller writes `shift.build.json`. An ambiguous submission requires reconciliation against job status. Preserve that receipt. After a successful build, the controller verifies the job identity, two completed placements and both entities before deriving fuel and ship delivery routes. Plate output is recorded independently. A full ship suppresses delivery. A failed or partially completed build earns no completed pair. There is no automatic demolition or replacement.

The live trial used Factorio 2.1 Space Age with bridge 0.2.8 in character mode. The two placements finished in 788 ticks. A later observation showed plates in the new furnace and the next graph survey credited both machines. The separate offline replay models simultaneous demand from four buffers under unlimited mining supply. It measures missed items, with a fixed travel and mining model and no path conflicts. Fewer missed items in that example do not establish a general speedup.

Related fork work includes #2, #3, #13 through #17 and #19. Compare different crew sizes and delays before changing the priority rule.
