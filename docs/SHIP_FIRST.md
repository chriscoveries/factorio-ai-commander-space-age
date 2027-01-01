# Inspect a starter workshop on Nauvis

Call `world_observe(scope="ship_first", params={"surface":"nauvis"})` to inspect a crash-site spaceship, nearby production and possible direct feeds. This query does not create plans, claim engineers, move inventory or change the game.

The bridge looks for a unique ship within 128 tiles of the origin. It checks the workshop within 24 tiles of the ship and stone and steel furnaces within 64 tiles. An absent or ambiguous ship, a changed ship location or a scan reaching 400 entities stops the query. A missing ship does not prevent other Commander tools from working.

- `nodes` lists positions, recipes, machine status and inventory snapshots. Each pair in `inferred_links` indexes this list from zero, from pickup to drop.
- `estimated_slots` assumes a five-slot vanilla ship and merged stacks. Unknown item types count as at least one slot. Quality, partial stacks and slot filters can make the estimate low.
- `warnings` flag possible overstock, unknown stock, unseeded items, missing space and unconfirmed science feeds.
- `tasks` are suggestions for investigation. A full assembler output can be reserved for downstream production. Check ownership, demand and actual flow before acting.

The pilot compares existing stacks against 24 iron plates, 20 copper plates, 8 gears, 80 belts and 20 inserters. It proposes at most one stack of each item, leaves eight plates at a furnace and skips sources with detectable outgoing inserters. Empty slots remain available. This policy does not enforce any physical limit on other inserters.

Geometry is a hint. An unobserved direct link may be served by a belt. Even a visible link may be unpowered, filtered or disabled by a circuit. Before expanding science, check current research and consumption using `world_observe(scope="research_bottleneck")`.
