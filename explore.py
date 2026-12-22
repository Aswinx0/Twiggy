import json, glob

files = glob.glob("data/**/*.json", recursive=True)
print(files)

for f in files:
    data = json.load(open(f, encoding="utf-8"))
    print("\n==", f, "| type:", type(data).__name__, "| count:", len(data))
    first = data[0] if isinstance(data, list) else data
    print(json.dumps(first, indent=2, ensure_ascii=False)[:800])