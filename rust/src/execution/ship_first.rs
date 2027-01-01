//! Read-only Nauvis starter policy. No I/O, inventory changes or construction.
use std::collections::{BTreeMap, BTreeSet};
pub(crate) type Point = [f64; 2];
pub(crate) type Stock = BTreeMap<String, i64>;
pub(crate) const SHIP: &str = "crash-site-spaceship";
const TARGETS: [(&str, i64, i64); 5] = [
    ("iron-plate", 100, 24),
    ("copper-plate", 100, 20),
    ("iron-gear-wheel", 100, 8),
    ("transport-belt", 100, 80),
    ("inserter", 50, 20),
];

#[derive(Debug)]
pub(crate) struct Node {
    pub name: String,
    pub pos: Point,
    pub recipe: String,
    pub status: String,
    pub stock: Stock,
    pub input: Stock,
    pub output: Stock,
}
impl Node {
    // Only infer edges for the known 2.1 starter geometry. These are not placement tests.
    fn contains(&self, p: Point) -> bool {
        let dx = p[0] - self.pos[0];
        let dy = p[1] - self.pos[1];
        match self.name.as_str() {
            SHIP => (-8.71..=6.91).contains(&dx) && (-3.31..=4.51).contains(&dy),
            "assembling-machine-1" | "assembling-machine-2" | "assembling-machine-3" | "lab" => {
                dx.abs() < 1.5 && dy.abs() < 1.5
            }
            "wooden-chest" | "iron-chest" | "steel-chest" => dx.abs() < 0.5 && dy.abs() < 0.5,
            "stone-furnace" | "steel-furnace" => dx.abs() < 1. && dy.abs() < 1.,
            _ => false,
        }
    }
}
#[derive(Debug, PartialEq)]
pub(crate) struct Task {
    pub action: &'static str,
    pub item: String,
    pub at: Point,
    pub count: i64,
}
#[derive(Debug, Default)]
pub(crate) struct Plan {
    pub links: BTreeSet<(usize, usize)>,
    pub tasks: Vec<Task>,
    pub warnings: Vec<String>,
    pub slots: i64,
    pub caps: Stock,
}

pub(crate) fn plan(nodes: &[Node], arms: &[(Point, Point)], sizes: &Stock) -> Plan {
    let mut out = Plan::default();
    let ships: Vec<_> = nodes
        .iter()
        .enumerate()
        .filter(|(_, n)| n.name == SHIP)
        .collect();
    let &[(depot, ship)] = ships.as_slice() else {
        out.warnings.push(
            if ships.is_empty() {
                "no_ship"
            } else {
                "ambiguous_ship"
            }
            .into(),
        );
        return out;
    };
    for (item, base, _) in TARGETS {
        let cap = sizes.get(item).copied().filter(|v| *v > 0).unwrap_or(base);
        out.caps.insert(item.into(), cap);
    }
    for (item, &qty) in &ship.stock {
        if qty <= 0 {
            continue;
        }
        if let Some(&cap) = out.caps.get(item) {
            out.slots += 1 + (qty - 1) / cap;
            if qty > cap {
                out.warnings.push(format!("over_stack:{item}"));
            }
        } else {
            out.slots += 1;
            out.warnings.push(format!("unassigned_stock:{item}"));
        }
    }
    let locate = |point| nodes.iter().position(|node| node.contains(point));
    for &(from, to) in arms {
        if let (Some(a), Some(b)) = (locate(from), locate(to)) {
            if a != b {
                out.links.insert((a, b));
            }
        }
    }
    let available = |item: &str| ship.stock.get(item).copied().unwrap_or(0);
    let free = (5 - out.slots).max(0);
    for (item, _, target) in TARGETS {
        let have = available(item);
        let deficit = target.min(out.caps[item]) - have;
        if deficit <= 0 {
            continue;
        }
        if have == 0 {
            // Empty slots are the player's to designate. A suggestion is not a delivery.
            let reason = if free == 0 { "check_slot" } else { "unseeded" };
            out.warnings.push(format!("{reason}:{item}"));
            continue;
        }
        let eligible = |n: &Node| {
            let minimum = if matches!(n.name.as_str(), "stone-furnace" | "steel-furnace") {
                8
            } else {
                0
            };
            let count = n.output.get(item).copied().unwrap_or(0);
            if arms.iter().any(|(pickup, _)| n.contains(*pickup))
                || (minimum == 0 && n.status != "full_output")
            {
                0
            } else {
                (count - minimum).max(0)
            }
        };
        let source = nodes
            .iter()
            .enumerate()
            .filter(|(_, n)| {
                n.recipe == item
                    || (matches!(n.name.as_str(), "stone-furnace" | "steel-furnace")
                        && n.output.contains_key(item))
            })
            .min_by_key(|(i, n)| {
                (
                    !out.links.contains(&(*i, depot)),
                    std::cmp::Reverse(eligible(n)),
                )
            });
        let (action, at, count) = match source {
            Some((i, _)) if out.links.contains(&(i, depot)) => continue,
            Some((_, n)) if eligible(n) > 0 => ("collect_to_ship", n.pos, deficit.min(eligible(n))),
            Some((_, n)) => ("check_producer", n.pos, 0),
            None => ("source_stock", ship.pos, deficit),
        };
        out.tasks.push(Task {
            action,
            item: item.into(),
            at,
            count,
        });
    }
    for (i, n) in nodes.iter().enumerate() {
        if n.status == "no_power" {
            out.tasks.push(Task {
                action: "restore_power",
                item: n.name.clone(),
                at: n.pos,
                count: 0,
            });
            continue;
        }
        if n.recipe == "automation-science-pack"
            && !out
                .links
                .iter()
                .any(|&(a, b)| a == i && nodes[b].name == "lab")
        {
            out.warnings.push(format!("verify_lab_feed:{i}"));
        }
        if n.status != "item_ingredient_shortage" && n.status != "no_ingredients" {
            continue;
        }
        let required: &[(&str, i64)] = match n.recipe.as_str() {
            "copper-cable" => &[("copper-plate", 1)],
            "electronic-circuit" => &[("copper-cable", 3), ("iron-plate", 1)],
            "iron-gear-wheel" => &[("iron-plate", 2)],
            "transport-belt" => &[("iron-plate", 1), ("iron-gear-wheel", 1)],
            "inserter" => &[
                ("iron-plate", 1),
                ("iron-gear-wheel", 1),
                ("electronic-circuit", 1),
            ],
            "automation-science-pack" => &[("iron-gear-wheel", 1), ("copper-plate", 1)],
            "logistic-science-pack" => &[("inserter", 1), ("transport-belt", 1)],
            _ => continue,
        };
        for &(item, qty) in required {
            if n.input.get(item).copied().unwrap_or(0) >= qty {
                continue;
            }
            let direct = out.links.iter().any(|&(a, b)| {
                b == i
                    && (nodes[a].recipe == item
                        || (a == depot && out.caps.contains_key(item))
                        || nodes[a].stock.contains_key(item))
            });
            if !direct {
                out.tasks.push(Task {
                    action: "verify_missing_feed",
                    item: item.into(),
                    at: n.pos,
                    count: 0,
                });
            }
        }
    }
    out.tasks.sort_by_key(|t| match t.action {
        "restore_power" => 0,
        "collect_to_ship" => 1,
        "source_stock" => 2,
        _ => 3,
    });
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    fn node(name: &str, x: f64, y: f64) -> Node {
        Node {
            name: name.into(),
            pos: [x, y],
            recipe: String::new(),
            status: String::new(),
            stock: Stock::new(),
            input: Stock::new(),
            output: Stock::new(),
        }
    }
    #[test]
    fn ship_first_blocks_sixth_stack() {
        let mut s = node(SHIP, -5., -6.);
        for (item, n) in [
            ("copper-plate", 140),
            ("iron-gear-wheel", 60),
            ("inserter", 20),
            ("transport-belt", 80),
        ] {
            s.stock.insert(item.into(), n);
        }
        let p = plan(&[s], &[], &Stock::new());
        assert_eq!(p.slots, 5);
        assert!(p.warnings.contains(&"check_slot:iron-plate".to_string()));
        assert!(p.tasks.is_empty());
    }
    #[test]
    fn ship_first_accepts_relative_links_and_detects_missing_feed() {
        let mut cable = node("assembling-machine-1", 14.5, 21.5);
        cable.recipe = "copper-cable".into();
        cable.status = "item_ingredient_shortage".into();
        let nodes = [node(SHIP, 15., 14.), cable];
        let absent = plan(&nodes, &[], &Stock::new());
        assert!(absent
            .tasks
            .iter()
            .any(|t| t.action == "verify_missing_feed"));
        let p = plan(&nodes, &[([13.5, 18.5], [13.5, 20.7])], &Stock::new());
        assert!(p.links.contains(&(0, 1)));
        assert!(!p.tasks.iter().any(|t| t.action == "verify_missing_feed"));
    }
    #[test]
    fn ship_first_reuses_finished_stock_and_existing_returns() {
        let mut s = node(SHIP, 0., 0.);
        s.stock.insert("inserter".into(), 18);
        let mut n = node("assembling-machine-1", 0., 7.5);
        n.recipe = "inserter".into();
        n.status = "full_output".into();
        n.output.insert("inserter".into(), 9);
        let nodes = [s, n];
        let p = plan(&nodes, &[], &Stock::new());
        assert!(p
            .tasks
            .iter()
            .any(|t| t.action == "collect_to_ship" && t.count == 2));
        let p = plan(&nodes, &[([0., 6.5], [0., 4.3])], &Stock::new());
        assert!(!p.tasks.iter().any(|t| t.item == "inserter"));
    }
    #[test]
    fn ship_first_no_unique_ship_no_tasks() {
        let ships = [node(SHIP, 0., 0.), node(SHIP, 5., 5.)];
        for slice in [&ships[..0], &ships[..]] {
            let p = plan(slice, &[], &Stock::new());
            assert!(p.tasks.is_empty() && !p.warnings.is_empty());
        }
    }
}
