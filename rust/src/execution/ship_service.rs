//! Read-only observation of a Nauvis starter workshop.
use super::{
    character::{read_point, stock},
    ship_first::{self, Node, Plan, Point, Stock, SHIP},
    Runtime,
};
use crate::core::{utils::lua_list, Error, Json, Result};
use serde_json::json;

struct Workshop {
    nodes: Vec<Node>,
    plan: Plan,
    depot: Point,
}

fn point(e: &Json) -> Result<Point> {
    read_point(e)
        .map(|(x, y)| [x, y])
        .ok_or_else(|| Error::Command("Incomplete ship scan".into()))
}

fn scan(rt: &Runtime, surface: &str) -> Result<Workshop> {
    if surface != "nauvis" {
        return Err(Error::Command("ship_first requires nauvis".into()));
    }
    let ctx = &rt.logistics;
    let bridge = ctx.bridge();
    let ships = bridge.call(
        "inspect_entities",
        json!({"surface":surface,"names":[SHIP],"radius":128,"limit":2}),
    )?;
    let depot = match lua_list(&ships["entities"]) {
        [s] if s["name"] == SHIP => point(s)?,
        [] => return Err(Error::Command("no_ship".into())),
        _ => return Err(Error::Command("ambiguous_ship".into())),
    };
    let raw = bridge.call(
        "inspect_entities",
        json!({
            "surface":surface, "position":{"x":depot[0],"y":depot[1]},"radius":64,
            "types":["container","assembling-machine","lab","inserter","furnace"],
            "machine_state":true,"inserter_positions":true,"limit":400
        }),
    )?;
    let rows = lua_list(&raw["entities"]);
    if rows.len() >= 400 {
        return Err(Error::Command("truncated_ship_scan".into()));
    }
    let mut nodes = Vec::new();
    let mut arms = Vec::new();
    for e in rows {
        if e["type"] == "inserter" {
            arms.push((point(&e["pickup"])?, point(&e["drop"])?));
            continue;
        }
        let pos = point(e)?;
        if e["type"] != "furnace" && (pos[0] - depot[0]).hypot(pos[1] - depot[1]) > 24. {
            continue;
        }
        nodes.push(Node {
            name: e["name"].as_str().unwrap_or_default().into(),
            pos,
            recipe: e["recipe"].as_str().unwrap_or_default().into(),
            status: e["status"].as_str().unwrap_or_default().into(),
            input: stock(&e["input"]),
            output: stock(&e["output"]),
            stock: stock(&e["chest"]),
        });
    }
    let ships: Vec<_> = nodes
        .iter()
        .filter(|n| n.name == SHIP)
        .map(|n| n.pos)
        .collect();
    if ships != [depot] {
        return Err(Error::Command("ship_changed".into()));
    }
    let data = ctx.data();
    let sizes: Stock = nodes
        .iter()
        .filter(|n| n.name == SHIP)
        .flat_map(|n| n.stock.keys())
        .filter_map(|k| data.items.get(k).map(|v| (k.clone(), v.stack_size)))
        .collect();
    let plan = ship_first::plan(&nodes, &arms, &sizes);
    Ok(Workshop { nodes, plan, depot })
}

pub(crate) fn observe(rt: &Runtime, surface: &str) -> Result<Json> {
    let w = scan(rt, surface)?;
    let p = w.plan;
    let nodes = w
        .nodes
        .iter()
        .map(|n| {
            json!({"name":n.name,"at":n.pos,"recipe":n.recipe,
        "status":n.status,"stock":n.stock,"input":n.input,"output":n.output})
        })
        .collect::<Vec<_>>();
    let tasks = p
        .tasks
        .iter()
        .map(|t| json!({"action":t.action,"at":t.at,"item":t.item,"count":t.count}))
        .collect::<Vec<_>>();
    Ok(
        json!({"surface":surface,"read_only":true,"depot":w.depot,"nodes":nodes,"inferred_links":p.links,
        "estimated_slots":p.slots,"stack_sizes":p.caps,"tasks":tasks,"warnings":p.warnings,
        "limits":"Direct inserter geometry only. Belt flow, circuits and slot filters are unverified."}),
    )
}
