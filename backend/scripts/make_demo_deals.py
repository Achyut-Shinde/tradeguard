"""Make SYNTHETIC demo deals around REAL supplier records, with an expected answer for evaluation.

Groups (expected answer in brackets):
  listed        OFAC SDN-listed companies                                 [BLOCKED]
  chain         unlisted companies our 50% rule blocks via owners          [BLOCKED]   (consistency check)
  control       unlisted companies OpenSanctions tags `sanction.control`   [flag = BLOCKED or REVIEW]
                (independent of our rules: OpenSanctions' own "controlled by sanctioned" tag)
  clean         unlisted companies with live owners, no sanction/risk tag  [CLEAR]
  unknown       fictional suppliers not in the data                        [CLEAR]
Supplier names are typed three ways (exact / legal form dropped / one typo) to test matching.
Buyers, amounts and products are fictional. Output: data/synthetic/demo_deals.csv

    uv run python -m scripts.make_demo_deals --per-group 25
"""
import argparse
import csv
import random
import re

from app.core.config import get_settings
from app.core.neo4j import run_read
from app.retrieval.entity_match import LEGAL_WORDS
from app.retrieval.ownership import RISK_TOPICS

SEED = 42
BUYERS = ["Pune Electronics Pvt Ltd", "Deccan Auto Parts Ltd", "Kaveri Textiles Ltd", "Narmada Pharma Ltd",
          "Sahyadri Machine Tools Ltd"]          # fictional
PRODUCTS = [("Integrated circuits", "8542.31"), ("Ball bearings", "8482.10"), ("Cotton yarn", "5205.11"),
            ("Radio navigation parts", "8526.91"), ("Steel pipes", "7304.19"), ("Laptops", "8471.30")]
FICTIONAL = ["Quillmont Trading FZE", "Ravensholt Logistics GmbH", "Saffron Coast Exports LLP",
             "Tervin Marine Supplies Ltd", "Bluefjord Components AB", "Orchid Delta Polymers Pte Ltd",
             "Cedarline Industrial SA", "Marigold Ferro Alloys Ltd", "Westgate Lumen Optics Inc",
             "Halvorsen Pumps AS"]

POOLS = {
    "listed": "MATCH (e:Entity:Company) WHERE e.ofac_sdn",
    "chain": "MATCH (e:Entity:Company) WHERE NOT e.is_sanctioned AND e.us50_status = 'BLOCKED'",
    "control": "MATCH (e:Entity:Company) WHERE NOT e.is_sanctioned AND 'sanction.control' IN e.topics",
    "clean": """MATCH (e:Entity:Company) WHERE NOT e.is_sanctioned AND e.us50_status IS NULL
                AND e.any50_status IS NULL AND none(t IN e.topics WHERE t STARTS WITH 'sanction' OR t IN $risk)
                AND EXISTS { (e)<-[:OWNS {status: 'live'}]-(:Entity) }""",
}
EXPECTED = {"listed": "BLOCKED", "chain": "BLOCKED", "control": "FLAG", "clean": "CLEAR", "unknown": "CLEAR"}


def typed_name(name: str, style: str, rng: random.Random) -> str:
    if style == "no_legal_form":
        words = [w for w in name.split() if re.sub(r"\W", "", w.casefold()) not in LEGAL_WORDS]
        return " ".join(words) if words else name
    if style == "typo":
        words = name.split()
        # typo in the most distinctive word (not a legal form like "ОТВЕТСТВЕННОСТЬЮ" / "Limited")
        i = max(range(len(words)), key=lambda k: (re.sub(r"\W", "", words[k].casefold()) not in LEGAL_WORDS,
                                                  len(words[k])))
        w = words[i]
        if len(w) >= 6:
            j = rng.randrange(1, len(w) - 2)
            words[i] = w[:j] + w[j + 1] + w[j] + w[j + 2:]   # swap two letters
        return " ".join(words)
    return name


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--per-group", type=int, default=25)
    args = parser.parse_args()
    rng = random.Random(SEED)
    rows = []
    for group, match in POOLS.items():
        pool = run_read(match + " RETURN e.id AS id, e.name AS name, e.countries AS countries "
                        "ORDER BY e.id LIMIT 3000", risk=sorted(RISK_TOPICS))
        for entity in rng.sample(pool, min(args.per_group, len(pool))):
            rows.append((group, entity))
    for name in FICTIONAL:
        rows.append(("unknown", {"id": "", "name": name, "countries": []}))

    out = get_settings().data_dir / "synthetic" / "demo_deals.csv"
    fields = ["deal_id", "buyer", "supplier_name", "supplier_country", "product", "hs_code", "amount", "currency",
              "payment_type", "group", "expected", "source_entity_id", "source_name", "name_style", "synthetic"]
    with out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for n, (group, entity) in enumerate(rows, start=1):
            style = ["exact", "no_legal_form", "typo"][n % 3] if group != "unknown" else "exact"
            product, hs = rng.choice(PRODUCTS)
            writer.writerow({
                "deal_id": f"DEMO-{n:03d}", "buyer": rng.choice(BUYERS),
                "supplier_name": typed_name(entity["name"], style, rng),
                "supplier_country": (entity["countries"] or [""])[0], "product": product, "hs_code": hs,
                "amount": rng.randrange(20, 900) * 1000, "currency": "USD", "payment_type": "Letter of credit",
                "group": group, "expected": EXPECTED[group], "source_entity_id": entity["id"],
                "source_name": entity["name"], "name_style": style, "synthetic": "deal synthetic; supplier real"
                if entity["id"] else "fully fictional"})
    print(f"Wrote {len(rows)} deals → {out}")


if __name__ == "__main__":
    main()
