import csv
import hashlib
import json
import re
import sys
import unittest
from collections import Counter, defaultdict
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urljoin, urlsplit
from xml.etree import ElementTree as ET

from pyshacl import validate
from rdflib import BNode, Graph, Literal, Namespace, RDF, URIRef
from rdflib.collection import Collection

import build
import changes_page

sys.path.insert(0, str(Path(__file__).resolve().parent / "extract"))
import carry_over  # noqa: E402

ROOT = build.ROOT
SCHEMA = Namespace("https://schema.org/")
OA = Namespace("http://www.w3.org/ns/oa#")
DC = Namespace("http://purl.org/dc/terms/")
DCAT = Namespace("http://www.w3.org/ns/dcat#")
PROV = Namespace("http://www.w3.org/ns/prov#")
SKOS = Namespace("http://www.w3.org/2004/02/skos/core#")
ELI = Namespace("http://data.europa.eu/eli/ontology#")
INTEGER_FIELDS = {"no", "age", "months", "start", "end", "place_order"}
BOOLEAN_FIELDS = {"in_table", "full_age", "exception_in_sentence"}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_csv(path, metadata):
    with path.open(encoding="utf-8", newline="") as file:
        for record in csv.DictReader(file):
            for key, value in metadata.items():
                if record.pop(key) != value:
                    raise AssertionError(f"CSV metadata mismatch: {key}")
            row = {}
            for key, value in record.items():
                if not value:
                    continue
                if key in INTEGER_FIELDS:
                    row[key] = int(value)
                elif key in BOOLEAN_FIELDS or key == "read_with_parent":
                    row[key] = json.loads(value)
                else:
                    row[key] = value
            yield row


class HTML(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.ids = []
        self.links = []
        self.scripts = []
        self.headings = []
        self.lang = None
        self.script = None
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        for attribute in ("href", "src", "cite"):
            if attribute in attrs:
                self.links.append(attrs[attribute])
        if tag == "html":
            self.lang = attrs.get("lang")
        if tag == "script":
            self.script = ""
            self.scripts.append((attrs.get("type"), None))
        if re.fullmatch(r"h[1-6]", tag):
            self.headings.append(int(tag[1]))

    def handle_data(self, text):
        if self.script is not None:
            self.script += text

    def handle_endtag(self, tag):
        if tag == "script":
            kind, _ = self.scripts[-1]
            self.scripts[-1] = kind, self.script
            self.script = None

    def linked_data(self):
        found = [text for kind, text in self.scripts if kind == "application/ld+json"]
        others = [kind for kind, _ in self.scripts if kind != "application/ld+json"]
        if len(found) != 1 or others not in ([], ["module"]):
            raise AssertionError("Expected one JSON-LD script")
        return json.loads(found[0])


def target_path(parsed, base, files):
    path = unquote(parsed.path[len(base.path):])
    if not path or path.endswith("/"):
        return path + "index.html"
    if path in files or PurePosixPath(path).suffix:
        return path
    return path + ".html"


def check_links(settings, files, pages, sitemap=()):
    base = urlsplit(settings.base_url)

    def ensure(source, link):
        parsed = urlsplit(urljoin(settings.url(source), link))
        if parsed.netloc != base.netloc or parsed.scheme != base.scheme:
            return
        if not parsed.path.startswith(base.path):
            raise AssertionError(f"{source}: {link} is outside the project path")
        path = target_path(parsed, base, files)
        if path not in files:
            raise AssertionError(f"{source}: missing target {link}")
        if parsed.fragment and (path not in pages or unquote(parsed.fragment) not in pages[path].ids):
            raise AssertionError(f"{source}: missing fragment {link}")

    def rdf_links(value):
        if isinstance(value, dict):
            identifier = value.get("@id", "")
            if identifier.startswith(settings.base_url):
                yield identifier
            for item in value.values():
                yield from rdf_links(item)
        elif isinstance(value, list):
            for item in value:
                yield from rdf_links(item)

    for path, page in pages.items():
        for href in page.links:
            ensure(path, href)
        for href in set(rdf_links(page.linked_data())):
            ensure(path, href)
    for link in sitemap:
        ensure("sitemap.xml", link)


def rdf_forest(graph):
    """Compare named triples and rooted blank-node trees independently of parser IDs."""
    seen = set()

    def normal_term(term):
        if not isinstance(term, BNode):
            return term
        if term in seen:
            raise AssertionError("A blank node has more than one incoming edge")
        seen.add(term)
        return frozenset(Counter(
            (predicate, normal_term(value)) for predicate, value in graph.predicate_objects(term)
        ).items())

    result = Counter((subject, predicate, normal_term(value))
                     for subject, predicate, value in graph if not isinstance(subject, BNode))
    if any(isinstance(subject, BNode) and subject not in seen for subject in graph.subjects()):
        raise AssertionError("An RDF blank node has no root")
    return result


def file_hashes(root):
    return {
        path.relative_to(root): hashlib.sha256(path.read_bytes()).digest()
        for path in root.rglob("*") if path.is_file()
    }


class BuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.input_path = ROOT / "input/rows.jsonl"
        cls.config_path = ROOT / "config.json"
        cls.settings = build.Settings.load(cls.config_path)
        cls.ns = Namespace(cls.settings.ns)
        cls.metadata = cls.settings.metadata()
        temp = TemporaryDirectory(dir=ROOT)
        cls.addClassCleanup(temp.cleanup)
        cls.temp = Path(temp.name)
        cls.dist = cls.temp / "dist"
        build.build(cls.input_path, cls.config_path, cls.dist)
        cls.data = cls.dist / cls.settings.data_path("")
        cls.law_dir = cls.dist / cls.settings.snapshot / "law"
        cls.age_dir = cls.dist / cls.settings.snapshot / "age"
        cls.source = [json.loads(line) for line in cls.input_path.read_text(encoding="utf-8").split("\n") if line]
        cls.conditions = list(read_csv(cls.data / "conditions.csv", cls.metadata))
        cls.exclusions = list(read_csv(cls.data / "not-conditions.csv", cls.metadata))
        cls.decisions = list(read_csv(cls.data / "decisions.csv", cls.metadata))
        cls.ttl = Graph().parse(cls.data / "conditions.ttl", format="turtle")
        cls.jsonld = Graph().parse(cls.data / "conditions.jsonld", format="json-ld")
        cls.shapes = Graph().parse(cls.dist / "shapes.ttl")
        cls.pages = {
            path.relative_to(cls.dist).as_posix(): HTML(path.read_text(encoding="utf-8"))
            for path in cls.dist.rglob("*.html")
        }

    def test_input_counts_and_preservation(self):
        self.assertEqual(len(self.source), 2771)
        self.assertEqual(len(self.conditions), 2370)
        self.assertEqual(len(self.exclusions), 401)
        self.assertEqual(len(self.decisions), 133)
        original = {row["no"]: row for row in self.source}
        rows = {row["no"]: row for row in self.conditions + self.exclusions}
        self.assertEqual(len(rows), len(self.source))
        self.assertEqual(rows.keys(), original.keys())
        for no, row in rows.items():
            self.assertEqual(
                {key: value for key, value in row.items() if key in original[no]},
                {key: value for key, value in original[no].items() if value is not None and value != ""},
                no,
            )
        self.assertTrue(all(row["role"] == "condition" for row in self.conditions))
        self.assertTrue(all(row["role"] != "condition" and "uri" not in row for row in self.exclusions))
        self.assertEqual(self.decisions, [rows[row["no"]] for row in self.source if row["checked"] == "decided"])
        for filename in ("conditions.csv", "not-conditions.csv", "decisions.csv"):
            content = (self.data / filename).read_bytes()
            self.assertFalse(content.startswith(b"\xef\xbb\xbf"))
            self.assertNotIn(b"\r", content)

    def test_ordinals_use_input_order(self):
        rows = {row["no"]: row for row in self.conditions + self.exclusions}
        counts = Counter()
        fragments = set()
        for original in self.source:
            row = rows[original["no"]]
            place = tuple(original.get(key) for key in (
                "law_id", "article", "paragraph", "item", "subitem1", "subitem2",
            ))
            counts[place] += 1
            self.assertEqual(row["place_order"], counts[place])
            pair = row["law_id"], row["fragment"]
            self.assertNotIn(pair, fragments)
            fragments.add(pair)
            if "uri" in row:
                self.assertEqual(row["uri"], self.settings.url(self.settings.law_path(row["law_id"])) + "#" + row["fragment"])
        self.assertEqual(len(fragments), len(self.source))

    def test_subitems_and_role_changes(self):
        fields = {"law_id": "123ABC", "law": "見本", "article": "31_23", "paragraph": "1",
                  "item": "1", "age": 0, "months": 11, "relation": "exact"}
        values = ("イ", "ロ", "1", "~e382a4", "e382a4", "イ-t1", "イ_ロ", "イ-ロ", "１")
        rows = [
            fields | {"no": number, "subitem1": value, "subitem2": "ロ", "role": "condition"}
            for number, value in enumerate(values, 1)
        ]
        rows.append(rows[0] | {"no": 100})
        path = self.temp / "subitems.jsonl"

        def write_sample():
            path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
            return list(build.numbered_rows(path, self.settings))

        before = write_sample()
        rows[0]["role"] = "label"
        after = write_sample()
        self.assertEqual(len({row["fragment"] for row in before}), len(rows))
        self.assertEqual([row["fragment"] for row in before], [row["fragment"] for row in after])
        self.assertEqual(before[0]["fragment"], "a31_23-p1-i1-s~e382a4-t~e383ad-n1")
        self.assertEqual(before[-1]["fragment"], "a31_23-p1-i1-s~e382a4-t~e383ad-n2")
        self.assertEqual(before[-1]["uri"], after[-1]["uri"])
        self.assertEqual(before[0]["duration"], "P11M")
        self.assertEqual(build.location_label(before[0]), "第31条の23第1項第1号・イ・ロ")

    def test_changes_quote_the_current_data(self):
        for change in changes_page.load():
            path = self.dist / "changes" / (change["date"] + ".html")
            text = path.read_text(encoding="utf-8")
            self.assertEqual(read_json(path.with_suffix(".json"))["topics"], change["topics"])
            for topic in change["topics"]:
                self.assertIn(topic["title"], text)
                for row in topic["laws"]:
                    with self.subTest(law=row["law"], article=row["article"]):
                        now = {"".join(r["sentence"].split()) for r in read_json(self.law_dir / (row["law_id"] + ".json"))["conditions"]}
                        self.assertTrue(set(row["before"]) & now)
                        self.assertFalse(set(row["after"]) & now)
                        self.assertNotEqual(row["source_before"], row["source_after"])

    def test_marks_only_the_changed_words(self):
        self.assertEqual(changes_page.marked("六歳以上の者", "十八歳以上の者", True), "<mark>六歳以上</mark>の者")
        self.assertEqual(changes_page.marked("夫、父母", "父母", True), "<del>夫、</del>父母")
        self.assertEqual(changes_page.marked("同じ文", "同じ文", False), "同じ文")

    def test_carry_over_keeps_reading_only_when_the_sentence_is_the_same(self):
        def row(article, **more):
            return {"law_id": "L", "sentence": "十八歳以上", "start": 0, "in_table": False, "article": article, **more}
        read = [row("1", who="甲"), row("2", who="乙")]
        self.assertEqual(carry_over.choose(row("1"), read, 0, 1)["who"], "甲")
        self.assertIsNone(carry_over.choose(row("3"), read, 0, 1))
        self.assertEqual(carry_over.choose(row("3"), read[:1], 0, 1)["who"], "甲")
        self.assertIsNone(carry_over.choose(row("1"), [], 0, 1))

    def test_json_and_law_graphs_match(self):
        grouped = defaultdict(list)
        for row in self.conditions:
            grouped[row["law_id"]].append(row)
        self.assertEqual(len(grouped), 190)
        for extension in (".html", ".json", ".jsonld", ".ttl"):
            self.assertEqual(
                {path.stem for path in self.law_dir.glob("*" + extension)} - {"index"}, set(grouped),
            )
        laws = read_json(self.data / "laws.json")["laws"]
        self.assertEqual({law["law_id"]: law["count"] for law in laws}, {key: len(group) for key, group in grouped.items()})
        for law_id, records in grouped.items():
            with self.subTest(law_id=law_id):
                path = self.law_dir / law_id
                document = read_json(path.with_suffix(".json"))
                self.assertEqual(document["conditions"], records)
                self.assertEqual(document["metadata"], self.metadata)
                page = self.pages[path.with_suffix(".html").relative_to(self.dist).as_posix()]
                self.assertEqual(set(page.ids), {"legislation", "version", *(row["fragment"] for row in records)})
                jsonld = read_json(path.with_suffix(".jsonld"))
                self.assertEqual(page.linked_data(), jsonld)
                local_ttl = Graph().parse(path.with_suffix(".ttl"), format="turtle")
                local_jsonld = Graph().parse(path.with_suffix(".jsonld"), format="json-ld")
                self.assertEqual(rdf_forest(local_ttl), rdf_forest(local_jsonld))
                self.assertEqual({str(node) for node in local_ttl.subjects(RDF.type, self.ns.AgeCondition)},
                                 {row["uri"] for row in records})

    def test_rdf_values_match_csv(self):
        self.assertEqual(rdf_forest(self.ttl), rdf_forest(self.jsonld))
        self.assertEqual(
            {str(node) for node in self.ttl.subjects(RDF.type, self.ns.AgeCondition)},
            {row["uri"] for row in self.conditions},
        )
        for row in self.conditions:
            with self.subTest(no=row["no"]):
                self.check_rdf_row(self.ttl, row)

    def check_rdf_row(self, rdf, row):
        node = URIRef(row["uri"])
        law = rdf.value(node, SCHEMA.isPartOf, any=False)
        self.assertIn((law, RDF.type, SCHEMA.Legislation), rdf)
        for field, subject, predicate, expected in (
            ("law_id", law, SCHEMA.legislationIdentifier, row["law_id"]),
            ("law", law, SCHEMA.name, row.get("law")),
            ("law_num", law, SCHEMA.identifier, row.get("law_num")),
            ("revision", law, SCHEMA.version, row.get("revision")),
            ("no", node, SCHEMA.identifier, row["no"]),
            ("place_order", node, SCHEMA.position, row["place_order"]),
            ("source", node, DC.source, row.get("source")),
            ("api_url", node, PROV.wasDerivedFrom, row.get("api_url")),
            ("note", node, SKOS.editorialNote, row.get("note")),
            ("duration", node, SCHEMA.duration, row.get("duration")),
            ("in_force_since", law, ELI.first_date_entry_in_force,
             build.iso_date(row["in_force_since"]) if "in_force_since" in row else None),
            *((field, node, self.ns[term], row.get(field))
              for field, (term, *_) in build.LOCAL_FIELDS.items()),
        ):
            actual = rdf.value(subject, predicate, any=False)
            if field in {"no", "place_order", "age", "months", *BOOLEAN_FIELDS} and actual is not None:
                actual = actual.toPython()
            elif field == "relation" and actual is not None:
                self.assertIn((actual, RDF.type, SKOS.Concept), rdf)
                actual = str(actual).removeprefix(self.settings.ns)
            elif field == "read_with_parent" and actual is not None:
                actual = [str(item) for item in Collection(rdf, actual)]
            elif actual is not None:
                actual = str(actual)
            self.assertEqual(actual, expected, field)

        target = rdf.value(node, OA.hasTarget, any=False)
        sentence = rdf.value(target, OA.hasSource, any=False)
        self.assertEqual(rdf.value(sentence, SCHEMA.text, any=False), Literal(row["sentence"], lang="ja"))
        selectors = {rdf.value(selector, RDF.type): selector for selector in rdf.objects(target, OA.hasSelector)}
        quote = selectors[OA.TextQuoteSelector]
        position = selectors[OA.TextPositionSelector]
        self.assertEqual(str(rdf.value(quote, OA.exact)), row["age_text"])
        self.assertEqual(rdf.value(position, OA.start).toPython(), row["start"])
        self.assertEqual(rdf.value(position, OA.end).toPython(), row["end"])
        self.assertEqual(row["sentence"][row["start"]:row["end"]], row["age_text"])

    def test_age_pages_and_summary(self):
        expected = defaultdict(list)
        for row in self.conditions:
            expected[row["age"]].append(row)
        ages = read_json(self.data / "ages.json")["ages"]
        self.assertEqual(len(ages), 46)
        self.assertEqual([year["age"] for year in ages], sorted(expected))
        for extension in (".html", ".json", ".txt"):
            self.assertEqual({path.stem for path in self.age_dir.glob("*" + extension)} - {"index"},
                             {str(age) for age in expected})
        for year in ages:
            age = year["age"]
            with self.subTest(age=age):
                rows = expected[age]
                counts = Counter(row["relation"] for row in rows)
                self.assertEqual(year["count"], len(rows))
                self.assertEqual(year["by_relation"], {key: counts[key] for key in build.RELATIONS})
                document = read_json(self.age_dir / f"{age}.json")
                html_path = self.age_dir / f"{age}.html"
                page = self.pages[html_path.relative_to(self.dist).as_posix()]
                graph = page.linked_data()["@graph"]
                items = next(node for node in graph if "schema:ItemList" in node["@type"])
                self.assertEqual(sorted(item["@id"] for item in items["schema:itemListElement"]), sorted(row["uri"] for row in rows))
                self.assertEqual(document["by_relation"], year["by_relation"])
                self.assertEqual([group["relation"] for group in document["groups"]],
                                 [key for key in build.RELATIONS if counts[key]])
                for group in document["groups"]:
                    listed = [row for row in rows if row["relation"] == group["relation"]]
                    self.assertEqual(group["conditions"], listed)
                    self.assertEqual(group["count"], len(listed))
                    for row in listed:
                        self.assertIn(row["uri"], page.links)
                        if row["months"]:
                            self.assertIn(f'（{age} 歳 {row["months"]} か月）', html_path.read_text(encoding="utf-8"))

    def test_catalog_and_attribution(self):
        dataset = URIRef(self.settings.url("#dataset"))
        self.assertIn((dataset, RDF.type, DCAT.Dataset), self.ttl)
        distributions = set(self.ttl.objects(dataset, DCAT.distribution))
        self.assertEqual(distributions, {URIRef(self.settings.url(self.settings.data_path(name)))
                                         for name in build.DATA_FILES})
        for distribution in distributions:
            self.assertIn((distribution, RDF.type, DCAT.Distribution), self.ttl)
            self.assertIn((distribution, DCAT.downloadURL, distribution), self.ttl)
            self.assertIn((distribution, DC.license, URIRef(build.CC_BY)), self.ttl)
            self.assertIn((distribution, DC.rights, Literal(build.ATTRIBUTION, lang="ja")), self.ttl)
        for path, page in self.pages.items():
            content = (self.dist / path).read_text(encoding="utf-8")
            self.assertEqual(page.lang, "ja")
            self.assertEqual(page.headings.count(1), 1)
            self.assertEqual(page.headings[0], 1)
            self.assertTrue(all(after <= before + 1 for before, after in zip(page.headings, page.headings[1:])))
            self.assertIn(build.ATTRIBUTION, content.split("<footer>")[-1])
            self.assertIn(build.SCOPE, content.split("<footer>")[-1])
            self.assertIn(self.settings.url("style.css"), page.links)
        self.assertEqual((self.dist / "style.css").read_bytes(), (build.ROOT / "style.css").read_bytes())
        ns_html = self.pages["ns.html"].linked_data()
        self.assertEqual(set(Graph().parse(data=json.dumps(ns_html), format="json-ld")),
                         set(Graph().parse(self.dist / "ns.ttl")))

    def test_all_local_links_and_sitemap(self):
        files = {path.relative_to(self.dist).as_posix() for path in self.dist.rglob("*") if path.is_file()}
        sitemap = ET.parse(self.dist / "sitemap.xml")
        self.assertFalse(sitemap.findall(".//{*}lastmod"))
        links = [node.text for node in sitemap.findall(".//{*}loc")]
        self.assertEqual(len(links), len(set(links)))
        self.assertEqual(len(links), len(self.pages) - 1)
        check_links(self.settings, files, self.pages, links)

    def test_broken_link_fails(self):
        for missing, error in (
            ("missing.html", "missing target"),
            ("index.html#missing", "missing fragment"),
        ):
            with self.subTest(missing=missing):
                page = HTML(f'<a href="{missing}">見本</a><script type="application/ld+json">{{}}</script>')
                with self.assertRaisesRegex(AssertionError, error):
                    check_links(self.settings, {"index.html"}, {"index.html": page})

    def test_escaping_and_optional_fields(self):
        text = '<!--<script></script><img src=x> & "年齢"'
        body = build.quote_html({"sentence": text})
        self.assertNotIn("<img", body)
        self.assertIn("&lt;img", body)
        node = {"@id": self.settings.url(), "schema:name": text}
        result = build.html_page(self.settings, "", text, body, [node])
        self.assertNotIn("<img", result)
        self.assertEqual(HTML(result).linked_data()["@graph"], [node])
        raw = self.temp / "optional.jsonl"
        raw.write_text(json.dumps({
            "no": 1, "law_id": "123ABC", "article": "1", "paragraph": "1", "role": "condition",
            "age": 1, "months": 0, "who": "", "note": None, "for": "",
        }) + "\n", encoding="utf-8")
        row, = build.numbered_rows(raw, self.settings)
        self.assertFalse({"who", "note", "for", "api_url", "source", "sentence"} & row.keys())
        rdf = build.condition_node(self.settings, row)
        self.assertFalse({"ns:aiWho", "ns:aiFor", "oa:hasTarget", "dcterms:source"} & rdf.keys())
        with self.assertRaises(ValueError):
            build.json_text({"value": float("nan")})

    def test_shacl_accepts_snapshot(self):
        conforms, _, details = validate(self.ttl, shacl_graph=self.shapes, inference="none")
        self.assertTrue(conforms, details)

    def test_shacl_rejects_missing_fields(self):
        path = self.law_dir / (self.conditions[0]["law_id"] + ".ttl")
        node = URIRef(self.conditions[0]["uri"])
        for name in (self.ns.relation, OA.hasTarget, DC.source, PROV.wasDerivedFrom):
            invalid = Graph().parse(path, format="turtle")
            self.assertTrue(list(invalid.objects(node, name)), name)
            invalid.remove((node, name, None))
            conforms, _, _ = validate(invalid, shacl_graph=self.shapes, inference="none")
            self.assertFalse(conforms, name)
        for kind in (OA.TextQuoteSelector, OA.TextPositionSelector):
            invalid = Graph().parse(path, format="turtle")
            target = invalid.value(node, OA.hasTarget)
            selector = next(item for item in invalid.objects(target, OA.hasSelector) if (item, RDF.type, kind) in invalid)
            invalid.remove((target, OA.hasSelector, selector))
            self.assertFalse(validate(invalid, shacl_graph=self.shapes, inference="none")[0], kind)

    def test_sample_is_published(self):
        sample = list(read_csv(self.data / "sample.csv", self.metadata))
        self.assertEqual(len({row["no"] for row in sample}), 100)
        conditions = {row["no"] for row in self.conditions}
        self.assertEqual({row["no"] for row in sample if row["is_condition"] == "true"}, {row["no"] for row in sample} & conditions)

    def test_shacl_rejects_changed_value(self):
        path = self.law_dir / (self.conditions[0]["law_id"] + ".ttl")
        invalid = Graph().parse(path, format="turtle")
        node = URIRef(self.conditions[0]["uri"])
        target = invalid.value(node, OA.hasTarget)
        selector = next(item for item in invalid.objects(target, OA.hasSelector)
                        if (item, RDF.type, OA.TextQuoteSelector) in invalid)
        invalid.set((selector, OA.exact, Literal("壊した値")))
        conforms, _, details = validate(invalid, shacl_graph=self.shapes, inference="none")
        self.assertFalse(conforms, details)
        self.assertIn("一文の指定範囲と年齢の引用が一致しません。", details)

    def test_repeat_build_is_byte_identical(self):
        other = self.temp / "second"
        build.build(self.input_path, self.config_path, other)
        first = file_hashes(self.dist)
        self.assertEqual(file_hashes(other), first)
        build.build(self.input_path, self.config_path, other)
        self.assertEqual(file_hashes(other), first)


if __name__ == "__main__":
    unittest.main()
