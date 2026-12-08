import json

with open("information_tree.json", encoding="utf-8") as f:
    tree = json.load(f)

with open("resource_catalog_candidate.json", encoding="utf-8") as f:
    catalog = json.load(f)

known_ids = {r["id"] for r in catalog["resources"]}
total = mapped = 0

for category in tree["categories"]:
    for subcategory in category.get("children", []):
        for topic in subcategory.get("topics", []):
            total += 1
            if any(rid in known_ids for rid in topic.get("resource_ids", [])):
                mapped += 1

print(f"Total topics: {total}")
print(f"Topics with resources: {mapped}")
print(f"Topics without resources: {total - mapped}")
print(f"Coverage: {mapped / total:.1%}")