"""
build_graph.py — Curry-Honor Graph Builder
==========================================
Reads data/profiles.json and produces data/graph_data.json
with nodes (entities) and edges (transitions) for the frontend.

Privacy:
    - Profile IDs are SHA-256 hashed before export.
    - Only short hash prefixes (8 chars) appear in output.
    - The raw data/profiles.json is .gitignored.

Usage:
    python scripts/build_graph.py
"""

import hashlib
import json
import os
from collections import defaultdict

# ---------------------------------------------------------------------------
# CONFIGURATION
# ---------------------------------------------------------------------------

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROFILES_PATH = os.path.join(BASE_DIR, "data", "profiles.json")
OUTPUT_PATH = os.path.join(BASE_DIR, "data", "graph_data.json")

# Salt for hashing — change this to re-anonymize all IDs
HASH_SALT = "curry-honor-nhh-2025"

# Node classification rules — extend as the dataset grows
NODE_TYPES = {
    # Schools / Universities
    "NHH": "school",
    "University of St.Gallen": "school",
    "Nova SBE": "school",
    "LSE": "school",
    "HEC Paris": "school",
    "University of Oxford": "school",
    "European University Institute": "school",
    "NUS": "school",
    "UiB": "school",
    "National Taiwan University": "school",
    "Peking University": "school",
    "University of Oslo": "school",
    "Amalie Skram VGS": "school",
    # Consulting
    "BCG": "consulting",
    "McKinsey": "consulting",
    # Finance / Banking
    "DNB Asset Management": "finance",
    "DNB Markets": "finance",
    "ABG Sundal Collier": "finance",
    "Altor Equity Partners": "finance",
    "Norges Bank": "finance",
    "Kukula Capital": "finance",
    "HKCM": "finance",
    "Arta+": "finance",
    # Public Sector / Government
    "Forsvaret": "public",
    "Norwegian Embassy Beijing": "public",
    "Ministry of Finance": "public",
    "FAIR": "public",
    # Startups / Entrepreneurship
    "Arkwright X": "startup",
    "Askeladden & Co": "startup",
    "Okkult Eyewear": "startup",
    "Crunched": "startup",
    "Y Combinator": "startup",
    "Wellvector": "startup",
}


# ---------------------------------------------------------------------------
# ANONYMIZATION
# ---------------------------------------------------------------------------

def hash_profile_id(raw_id: str) -> str:
    """
    One-way hash a profile ID so the original cannot be recovered.
    Returns an 8-char hex prefix (e.g. 'a3f8c1d2').
    """
    salted = f"{HASH_SALT}:{raw_id}"
    return hashlib.sha256(salted.encode("utf-8")).hexdigest()[:8]


def classify_node(name: str) -> str:
    """Return the type string for a node. Falls back to 'other'."""
    return NODE_TYPES.get(name, "other")


# ---------------------------------------------------------------------------
# CORE PIPELINE
# ---------------------------------------------------------------------------

def load_profiles(path: str) -> list:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def build_transitions(profiles: list) -> tuple:
    """
    Walk each profile's journey and emit (source, target) pairs.
    Returns:
        edges  — dict[(src, tgt)] -> {"weight": int, "profiles": [hashed_id]}
        nodes  — dict[name]       -> {"traffic_in": int, "traffic_out": int,
                                       "profiles": set(hashed_id)}
    """
    edges = defaultdict(lambda: {"weight": 0, "profiles": []})
    nodes = defaultdict(lambda: {"traffic_in": 0, "traffic_out": 0, "profiles": set()})

    for profile in profiles:
        pid = hash_profile_id(profile["id"])  # Anonymize!
        journey = sorted(profile["journey"], key=lambda s: s["start"])

        for stop in journey:
            nodes[stop["name"]]["profiles"].add(pid)

        for i in range(len(journey) - 1):
            src = journey[i]["name"]
            tgt = journey[i + 1]["name"]
            key = (src, tgt)
            edges[key]["weight"] += 1
            if pid not in edges[key]["profiles"]:
                edges[key]["profiles"].append(pid)

            nodes[src]["traffic_out"] += 1
            nodes[tgt]["traffic_in"] += 1

    return edges, nodes


def build_graph_json(edges: dict, nodes: dict) -> dict:
    """
    Assemble the final JSON payload consumed by the frontend.
    Profile IDs are already hashed at this point.
    """
    node_list = []
    for name, meta in nodes.items():
        traffic_score = meta["traffic_in"] + meta["traffic_out"]
        node_list.append({
            "id": name,
            "type": classify_node(name),
            "traffic_in": meta["traffic_in"],
            "traffic_out": meta["traffic_out"],
            "traffic_score": traffic_score,
            "alumni_count": len(meta["profiles"]),
            # Only counts — no IDs in export for extra privacy
        })

    edge_list = []
    for (src, tgt), meta in edges.items():
        edge_list.append({
            "source": src,
            "target": tgt,
            "weight": meta["weight"],
            # Profile hashes omitted from edges for privacy
        })

    # Sort for deterministic output
    node_list.sort(key=lambda n: (-n["traffic_score"], n["id"]))
    edge_list.sort(key=lambda e: (-e["weight"], e["source"], e["target"]))

    return {
        "_meta": {
            "description": "Curry-Honor graph data — auto-generated by build_graph.py",
            "total_nodes": len(node_list),
            "total_edges": len(edge_list),
            "total_profiles": len({p for n in nodes.values() for p in n["profiles"]}),
            "privacy": "Profile IDs are SHA-256 hashed. Raw data is .gitignored.",
        },
        "nodes": node_list,
        "edges": edge_list,
    }


# ---------------------------------------------------------------------------
# FUTURE: POWER RANKING ALGORITHM
# ---------------------------------------------------------------------------
#
#   The "Power Ranking" will assign a single prestige score to each node.
#
#   Formula (v1):
#       PowerScore(node) = α · InDegree(node)
#                        + β · Σ EdgeWeight(incoming)
#                        + γ · PageRank(node)            ← via networkx
#                        + δ · AvgDestinationPrestige    ← recursive
#
#   Where:
#       α, β, γ, δ  are tunable coefficients (start with 1.0 each).
#       InDegree     = number of unique profiles arriving at node.
#       EdgeWeight   = sum of all incoming edge weights.
#       PageRank     = networkx.pagerank(G) on the directed graph.
#       AvgDestPrestige = mean PowerScore of nodes people go to AFTER
#                         this node (measures "launch-pad" quality).
#
#   Implementation plan:
#       1. Build a networkx.DiGraph from edges.
#       2. Compute PageRank.
#       3. Iterate to convergence for the recursive AvgDestPrestige term.
#       4. Normalize scores to [0, 100].
#       5. Attach "power_score" to each node in graph_data.json.
#
# ---------------------------------------------------------------------------


def main():
    print("=" * 60)
    print("  Curry-Honor · Graph Builder")
    print("=" * 60)

    profiles = load_profiles(PROFILES_PATH)
    print(f"  Loaded {len(profiles)} profiles from {PROFILES_PATH}")

    edges, nodes = build_transitions(profiles)
    print(f"  Found  {len(nodes)} unique nodes")
    print(f"  Found  {len(edges)} unique edges")

    graph = build_graph_json(edges, nodes)

    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(graph, f, indent=2, ensure_ascii=False)

    print(f"  Exported graph_data.json -> {OUTPUT_PATH}")
    print()

    # Quick stats
    top_nodes = graph["nodes"][:5]
    print("  Top 5 nodes by traffic score:")
    for n in top_nodes:
        print(f"    {n['id']:30s}  score={n['traffic_score']}  type={n['type']}  alumni={n['alumni_count']}")

    print()
    top_edges = graph["edges"][:5]
    print("  Top 5 edges by weight:")
    for e in top_edges:
        print(f"    {e['source']:30s} -> {e['target']:30s}  weight={e['weight']}")

    print()
    print("  Done. (Profile IDs have been SHA-256 hashed.)")


if __name__ == "__main__":
    main()
