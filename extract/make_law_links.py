"""法律ごとの外のデータへのつながりを作る。Wikidata は e-Gov 法令 ID（P8610）の一致だけ、典拠は題が一つだけに当たった物だけ。
使い方: python3 make_law_links.py <laws.json> <出す law_links.json> <学習指導要領LOD の all-20250927.ttl.gz>"""
import collections, json, re, subprocess, sys, time, urllib.parse, urllib.request
laws = {l["law_id"]: l["law"] for l in json.load(open(sys.argv[1]))["laws"]}
def wikidata(s):
    r = urllib.request.Request("https://query.wikidata.org/sparql", data=urllib.parse.urlencode({"query": s, "format": "json"}).encode(),
                               headers={"User-Agent": "generic-client", "Accept": "application/sparql-results+json"})
    return json.load(urllib.request.urlopen(r, timeout=70))["results"]["bindings"]
def ndl(names):
    return ndl_query("PREFIX rdfs:<http://www.w3.org/2000/01/rdf-schema#> SELECT ?s ?l WHERE { ?s rdfs:label ?l . FILTER(?l IN (%s)) }" % ",".join(f'"{n}"' for n in names))
def ndl_query(s):
    r = subprocess.run(["curl", "-s", "-f", "-G", "--max-time", "40", "https://id.ndl.go.jp/auth/ndla/sparql", "--data-urlencode", "query=" + s, "-H", "Accept: application/sparql-results+json"], capture_output=True, text=True, check=True).stdout
    time.sleep(2)
    return json.loads(r)["results"]["bindings"]
wd = collections.defaultdict(set); index = collections.defaultdict(set); auth = collections.defaultdict(set)
for x in wikidata("SELECT ?id ?i ?ndl WHERE { VALUES ?id {%s} ?i wdt:P8610 ?id. OPTIONAL{?i wdt:P8635 ?ndl} }" % " ".join(f'"{i}"' for i in laws)):
    wd[x["id"]["value"]].add(x["i"]["value"].split("/")[-1])
    if "ndl" in x: index[x["id"]["value"]].add(x["ndl"]["value"])
names = [n for n in laws.values() if len(n) <= 40]
for i in range(0, len(names), 25):
    for x in ndl(names[i:i + 25]): auth[x["l"]["value"]].add(x["s"]["value"])
# 同じ題でも、全部改正の前の法律を指す典拠がある。注記の「以後には「…」 (典拠ID: …) を使用」を見て、今の法律の典拠へ移る
uris = sorted({u for v in auth.values() for u in v}); notes = collections.defaultdict(list)
for i in range(0, len(uris), 20):
    for x in ndl_query("PREFIX skos:<http://www.w3.org/2004/02/skos/core#> SELECT ?s ?n WHERE { ?s skos:note ?n . FILTER(?s IN (%s)) }" % ",".join(f"<{u}>" for u in uris[i:i + 20])):
        notes[x["s"]["value"]].append(x["n"]["value"])
moved = []
for name, found in auth.items():
    for u in list(found):
        for n in notes[u]:
            m = re.search(r"以後には.*?典拠ID: *(\d*) *\)", n)
            if m:
                found.discard(u); moved.append((name, n))
                if m.group(1): found.add("http://id.ndl.go.jp/auth/ndlna/" + m.group(1))
print("注記のある典拠", len(notes), "前の法律なので移した", len(moved)); [print("  ", *x) for x in moved]
for u in uris:
    for n in notes[u]: print("  注記", u.split("/")[-1], n[:110])
# DBpedia Japanese: Wikidata の項目が指す日本語版の記事の名から URI を作り、DBpedia に実在する物だけを残す
def dbpedia(query):
    r = subprocess.run(["curl", "-s", "-f", "-L", "-G", "--max-time", "60", "https://ja.dbpedia.org/sparql", "--data-urlencode", "query=" + query, "-H", "Accept: application/sparql-results+json"], capture_output=True, text=True, check=True).stdout
    time.sleep(1)
    return json.loads(r)["results"]["bindings"]
items = [next(iter(v)) for v in wd.values() if len(v) == 1]; article = {}
for x in wikidata("SELECT ?i ?t WHERE { VALUES ?i {%s} ?a schema:about ?i ; schema:isPartOf <https://ja.wikipedia.org/> ; schema:name ?t }" % " ".join("wd:" + i for i in items)):
    article[x["i"]["value"].split("/")[-1]] = "http://ja.dbpedia.org/resource/" + x["t"]["value"].replace(" ", "_")
alive = set(); pages = sorted(article.values())
for i in range(0, len(pages), 20):
    alive |= {x["s"]["value"] for x in dbpedia("SELECT DISTINCT ?s WHERE { VALUES ?s {%s} ?s rdfs:label ?o }" % " ".join(f"<{u}>" for u in pages[i:i + 20]))}
print("日本語版の記事", len(article), "DBpedia にある", len(alive), "無い", [u.split("/")[-1] for u in pages if u not in alive][:8])
# 学習指導要領 LOD: 今の版（コードの頭が 8）で、授業の中身として法律の名が出てくる項目。学校の運営の決まりとして出る学校教育法は入れない
import gzip
course = collections.defaultdict(dict); subject = None
TOKEN = re.compile(r"^<https://w3id\.org/jp-cos/(\w{16})>|schema:description '''(.*?)'''", re.S | re.M)
for m in TOKEN.finditer(gzip.open(sys.argv[3], "rt", encoding="utf-8").read()):
    if m.group(1): subject = m.group(1); continue
    if not subject or not subject.startswith("8"): continue
    for i, name in laws.items():
        k = m.group(2).find(name)
        if k < 0 or len(name) < 3 or name == "学校教育法" or (k and re.match("[一-龥ァ-ヶ]", m.group(2)[k - 1])): continue
        course[i]["https://w3id.org/jp-cos/" + subject] = re.sub(r"\s+", " ", m.group(2)).strip()
out = {}
for i, name in laws.items():
    rec = {}
    if len(wd[i]) == 1: rec["wikidata"] = next(iter(wd[i]))
    if article.get(rec.get("wikidata")) in alive: rec["dbpedia_ja"] = article[rec["wikidata"]]
    if course[i]: rec["course_of_study"] = [{"uri": u, "text": t} for u, t in sorted(course[i].items())]
    if len(index[i]) == 1: rec["ndl_law_index"] = next(iter(index[i]))
    if auth[name]: rec["ndl_authorities"] = sorted(auth[name])
    if rec: out[i] = rec
json.dump(out, open(sys.argv[2], "w", encoding="utf-8"), ensure_ascii=False, indent=1)
c = collections.Counter(k for r in out.values() for k in r); print("法律", len(laws), "つながり", dict(c), "項目が複数", sum(len(v) > 1 for v in wd.values()), "典拠が複数", sum(len(v) > 1 for v in auth.values()), [(k, sorted(v)) for k, v in auth.items() if len(v) > 1][:4])
