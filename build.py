"""Build the static snapshot from the supplied JSONL, using the standard library."""
import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote, urlencode, urlsplit
from xml.etree import ElementTree as ET

import sparql_page
import changes_page
import lesson_page
import view

ROOT = Path(__file__).resolve().parent
EGOV = "https://laws.e-gov.go.jp/"
CC_BY = "https://creativecommons.org/licenses/by/4.0/"
MIT = "https://opensource.org/license/mit"
ATTRIBUTION = (
    "出典：e-Gov 法令検索（https://laws.e-gov.go.jp/）の法令データ、"
    "公共データ利用規約（第1.0版）。条文から年齢の条件を取り出して加工したのは、この作品の作者（新宅えら）です。"
)
SCOPE = "見ているのは法律の本則だけです。附則、別表、政令、省令は入っていません。「成年」や「出生の日から三年」のように、年齢の数字を書かない条文も入っていません。"
LINKS_NOTE = (
    "法律ごとの外のデータへのつながりは、Wikidata（CC0）と、国立国会図書館の Web NDL Authorities から取得した典拠データ、"
    "日本法令索引の番号（Wikidata にある値）、DBpedia Japanese、学習指導要領LOD（CC BY 4.0）です。Wikidata とは e-Gov の法令 ID の一致で、典拠とは法律の題の一致でつなぎました。"
)
DATA_LICENSE = f"データは CC BY 4.0（{CC_BY}）。作者は新宅えら。"
PROGRAM = "プログラムは MIT。"
INTERPRETATION = (
    "比べ方は条文の文言の型による分類です。誕生日の前日に年齢に達するかなど、法的な当てはめはしていません。"
)
RELATIONS = {
    "lessThan": "未満・満たない",
    "atLeast": "以上",
    "reached": "達した・達するまで",
    "fiscalYearEndAfterReaching": "達した日より後の最初の三月三十一日まで",
    "turning": "その年齢になる日・なる人",
    "atMost": "以下",
    "exact": "その年齢である",
    "moreThan": "超える",
    "upTo": "まで",
    "definedAge": "定年や上限として決めた年齢",
    "unclassified": "決められない",
}
ROLES = {
    "condition": "条件",
    "replacement": "読み替えの文",
    "label": "法律が付けた名の一部",
    "citation": "引用した題",
    "mention": "言及",
}
CHECKS = {
    "agreed": "規則と言語モデルの二つの読みが一致",
    "decided": "割れた所を原文で読み直して決めた",
    "open": "条件ではない行で、比べ方を決めていない",
}
INPUT_FIELDS = (
    "no", "law_id", "law", "law_num", "in_force_since", "article", "paragraph", "item",
    "subitem1", "subitem2", "in_table", "age", "months", "age_text", "written_with", "full_age",
    "relation", "start", "end", "sentence", "role", "exception_in_sentence", "who",
    "for", "checked", "note", "source", "elm", "revision", "anchor", "read_with_parent",
)
ABOUT = "「18 歳で何が変わる？」に条文で答えるオープンデータ。いまの日本の法律に書かれた年齢の条件を、年齢と法律の名前から引けます。"
LAW_NOTES = json.loads(Path(__file__).with_name("law_notes.json").read_text(encoding="utf-8"))
LAW_LINKS = json.loads(Path(__file__).with_name("input").joinpath("law_links.json").read_text(encoding="utf-8"))
SAMPLE = json.loads(Path(__file__).with_name("input").joinpath("sample.json").read_text(encoding="utf-8"))
LAW_FIELDS = ("law_id", "law", "law_num", "in_force_since", "revision")
RECORD_FIELDS = INPUT_FIELDS + ("place_order", "fragment", "uri", "duration", "api_url")
METADATA = {
    "attribution": ATTRIBUTION,
    "source_site": EGOV,
    "data_license": CC_BY,
    "data_notice": DATA_LICENSE,
    "links_notice": LINKS_NOTE,
    "scope": SCOPE,
    "program_license": MIT,
    "program_notice": PROGRAM,
}
DATA_FILES = {
    "conditions.csv": ("条件（CSV）", "text/csv"),
    "conditions.jsonld": ("条件（JSON-LD）", "application/ld+json"),
    "conditions.ttl": ("条件（Turtle）", "text/turtle"),
    "not-conditions.csv": ("条件に数えなかった行（CSV）", "text/csv"),
    "decisions.csv": ("原文で読み直して決めた行（CSV）", "text/csv"),
    "sample.csv": ("無作為に選んで条文と照らした 100 行（CSV）", "text/csv"),
    "ages.json": ("年齢別集計（JSON）", "application/json"),
    "laws.json": ("法律一覧（JSON）", "application/json"),
}
PREFIXES = {
    "schema": "https://schema.org/",
    "dcterms": "http://purl.org/dc/terms/",
    "dcat": "http://www.w3.org/ns/dcat#",
    "prov": "http://www.w3.org/ns/prov#",
    "oa": "http://www.w3.org/ns/oa#",
    "skos": "http://www.w3.org/2004/02/skos/core#",
    "eli": "http://data.europa.eu/eli/ontology#",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
    "sh": "http://www.w3.org/ns/shacl#",
}
# For values without a suitable, more general RDF property.
LOCAL_FIELDS = {
    "article": ("article", "条", "条の番号。枝番号はアンダースコアでつなぐ。", "xsd:string"),
    "paragraph": ("paragraph", "項", "項の番号。", "xsd:string"),
    "item": ("item", "号", "号の番号。枝番号はアンダースコアでつなぐ。", "xsd:string"),
    "subitem1": ("subitem1", "号の下の第一階層", "入力にある第一階層の記号。", "xsd:string"),
    "subitem2": ("subitem2", "号の下の第二階層", "入力にある第二階層の記号。", "xsd:string"),
    "in_table": ("inTable", "本則中の表", "本則の条文の中にある表の記載か。", "xsd:boolean"),
    "age": ("years", "年", "条件に現れる年齢の年の部分。", "xsd:integer"),
    "months": ("months", "月", "条件に現れる年齢の月の部分。", "xsd:integer"),
    "written_with": ("writtenWith", "年齢の書き方", "「十八歳」のように書く条文は「歳」、「年齢満十八年」のように書く条文は「年」。", "xsd:string"),
    "full_age": ("fullAge", "満の有無", "年齢の原文に「満」が付くか。", "xsd:boolean"),
    "relation": ("relation", "比べ方", INTERPRETATION, "skos:Concept"),
    "exception_in_sentence": ("exceptionInSentence", "一文中の例外", "入力で付けられた例外の印。", "xsd:boolean"),
    "who": ("aiWho", "誰の（AI 要約）", "対象となる人などについての AI の要約。", "xsd:string"),
    "for": ("aiFor", "何が決まる（AI 要約）", "何が決まるかについての AI の要約。", "xsd:string"),
    "checked": ("checked", "照合結果", "入力の照合区分を表す記号。", "xsd:string"),
    "elm": ("apiElement", "法令 API の要素名", "法令 API の elm パラメーターの値。", "xsd:string"),
    "anchor": ("sourceAnchor", "出典ページのアンカー", "入力に記された e-Gov のアンカー。", "xsd:string"),
    "read_with_parent": ("readWithParent", "上位の条文と読んだ欄", "入力で印のある要約欄を、入力順の RDF リストで示す。", "rdf:List"),
}

@dataclass(frozen=True)
class Settings:
    title: str
    base_url: str
    reference_date: str

    @classmethod
    def load(cls, path):
        settings = cls(**json.loads(path.read_text(encoding="utf-8")))
        url = urlsplit(settings.base_url)
        if (url.scheme not in {"https", "http"} or not url.netloc
                or not url.path.endswith("/") or url.query or url.fragment
                or re.search(r'[\s<>"{}|^\x5c`]', settings.base_url)):
            raise ValueError("base_url は末尾が / の HTTP(S) URL にしてください。")
        if date.fromisoformat(settings.reference_date).isoformat() != settings.reference_date:
            raise ValueError("reference_date は YYYY-MM-DD の形にしてください。")
        return settings

    @property
    def snapshot(self):
        return self.reference_date + "/"

    @property
    def ns(self):
        return self.base_url + "ns#"

    def url(self, path=""):
        return self.base_url + path

    def law_path(self, law_id):
        return self.snapshot + "law/" + law_id

    def age_path(self, age):
        return self.snapshot + f"age/{age}"

    def data_path(self, name="index.html"):
        return self.snapshot + "data/" + name

    def metadata(self):
        return {"reference_date": self.reference_date, **METADATA}


def nonfinite(value):
    raise ValueError(f"JSON に使えない数値 {value}")


def json_text(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n"


def put(root, path, value):
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(value, encoding="utf-8", newline="\n")


def save_json(root, path, value):
    put(root, path, json_text(value))


def part_id(value):
    """Keep letters in ASCII and digits/underscores; encode all other forms in UTF-8."""
    if re.fullmatch(r"[A-Za-z0-9_]+", value):
        return value
    # "~" separates the escape form from the ASCII form and never acts as a delimiter.
    return "~" + value.encode("utf-8").hex()


def numbered_rows(path, settings):
    places = Counter()
    seen_no = set()
    seen_ids = set()
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            try:
                data = json.loads(line, parse_constant=nonfinite)
                row = {key: data[key] for key in INPUT_FIELDS
                       if key in data and data[key] is not None and data[key] != ""}
                no, law_id = row["no"], row["law_id"]
                if type(no) is not int or no in seen_no:
                    raise ValueError("no は重複のない整数にしてください。")
                seen_no.add(no)
                if not re.fullmatch(r"[A-Za-z0-9]+", law_id):
                    raise ValueError("law_id の形が異なります。")
                if row["role"] not in ROLES or ("relation" in row and row["relation"] not in RELATIONS):
                    raise ValueError("未知の role または relation があります。")
                place = tuple(row.get(key) for key in ("article", "paragraph", "item", "subitem1", "subitem2"))
                # 条の無い法律（大正十年法律第百二号など）は、項から始まる。
                if place[1] is None or any(
                    part is None and any(following is not None for following in place[index + 1:])
                    for index, part in enumerate(place) if index
                ):
                    raise ValueError("項、または号以下の上位の場所がありません。")
                location = (law_id, *place)
                places[location] += 1
                order = places[location]
                fragment = "-".join(
                    letter + part_id(part) for letter, part in zip("apist", place) if part is not None
                ) + f"-n{order}"
                if (law_id, fragment) in seen_ids:
                    raise ValueError(f"場所の ID が重複しています ({fragment})。")
                seen_ids.add((law_id, fragment))
                row.update(place_order=order, fragment=fragment)
                if row["role"] == "condition":
                    if type(row["age"]) is not int or row["age"] < 0:
                        raise ValueError("条件の年齢の年は 0 以上の整数にしてください。")
                    row["uri"] = settings.url(settings.law_path(law_id)) + "#" + fragment
                if "age" in row and "months" in row:
                    row["duration"] = duration(row["age"], row["months"])
                if "revision" in row and "elm" in row:
                    row["api_url"] = (
                        EGOV + "api/2/law_data/" + quote(row["revision"], safe="")
                        + "?" + urlencode({"elm": row["elm"]})
                    )
                yield row
            except (KeyError, TypeError, ValueError, AttributeError) as error:
                raise ValueError(f"{path}:{line_number} {error}") from error


def duration(years, months):
    parts = (f"{years}Y" if years else "") + (f"{months}M" if months else "")
    return "P" + (parts or "0M")


def iso_date(value):
    return date.fromisoformat(value).isoformat()


def law_metadata(rows):
    data = {}
    for row in rows:
        for key in LAW_FIELDS:
            if key not in row:
                continue
            if key in data and data[key] != row[key]:
                raise ValueError(f'{row["law_id"]} に複数の {key} があります。')
            data[key] = row[key]
    return data


def csv_value(value):
    if isinstance(value, (bool, list)):
        return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return value


def save_csv(root, path, rows, settings, extra=()):
    metadata = settings.metadata()
    with (root / path).open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, (*RECORD_FIELDS, *extra, *metadata), lineterminator="\n",
                                quoting=csv.QUOTE_ALL)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: csv_value(value) for key, value in (row | metadata).items()})


def iri(value):
    return {"@id": value}


def ja(value):
    return {"@value": value, "@language": "ja"}


def typed(value, datatype):
    return {"@value": value, "@type": datatype}


def resource(identifier, kind, **properties):
    return {"@id": identifier, "@type": kind, **properties}


def rdf_metadata():
    return {
        "dcterms:source": iri(EGOV),
        "dcterms:license": iri(CC_BY),
        "dcterms:rights": [ja(ATTRIBUTION), ja(LINKS_NOTE), ja(DATA_LICENSE), ja(PROGRAM)],
        "dcterms:description": ja(SCOPE),
    }


def distribution(settings, path, label, media_type):
    url = settings.url(path)
    return resource(url, "dcat:Distribution", **rdf_metadata(), **{
        "dcterms:title": ja(label),
        "dcat:downloadURL": iri(url),
        "dcat:mediaType": iri("https://www.iana.org/assignments/media-types/" + media_type),
    })


def dataset(settings, distributions, parts=()):
    data = resource(settings.url("#dataset"), "dcat:Dataset", **rdf_metadata(), **{
        "dcterms:title": ja(settings.title),
        "dcterms:creator": ja("新宅えら"),
        "dcterms:date": typed(settings.reference_date, "xsd:date"),
        "dcat:landingPage": iri(settings.url()),
        "dcat:distribution": [iri(item["@id"]) for item in distributions],
    })
    if parts:
        data["dcterms:hasPart"] = [iri(row["uri"]) for row in parts]
    return data


def relation_nodes(settings):
    scheme = settings.ns + "relations"
    return [resource(scheme, "skos:ConceptScheme", **{
        "skos:prefLabel": ja("比べ方"),
        "skos:definition": ja(INTERPRETATION),
    }), *(resource(settings.ns + key, "skos:Concept", **{
        "skos:prefLabel": ja(label), "skos:notation": key, "skos:inScheme": iri(scheme),
    }) for key, label in RELATIONS.items())]


def law_links(law_id):
    """外のデータの、同じ法律を指す番号と頁。[(種類, 表の名, URI)]"""
    found = LAW_LINKS.get(law_id, {})
    links = []
    if "wikidata" in found:
        links.append(("wikidata", "Wikidata " + found["wikidata"], "http://www.wikidata.org/entity/" + found["wikidata"]))
    if "dbpedia_ja" in found:
        links.append(("dbpedia_ja", "DBpedia Japanese", found["dbpedia_ja"]))
    if "ndl_law_index" in found:
        links.append(("ndl_law_index", "日本法令索引（制定と改正の経過）", "https://hourei.ndl.go.jp/#/detail?lawId=" + found["ndl_law_index"]))
    links.extend(("ndl_authorities", "国立国会図書館の典拠", uri) for uri in found.get("ndl_authorities", ()))
    links.extend(("course_of_study", "学習指導要領LOD「" + item["text"] + "」", item["uri"]) for item in found.get("course_of_study", ()))
    return links


def law_node(settings, law):
    url = settings.url(settings.law_path(law["law_id"]))
    node = resource(url + "#legislation", "schema:Legislation", **{
        "schema:legislationIdentifier": law["law_id"],
        "schema:url": iri(url),
    })
    for field, predicate, convert in (
        ("law", "schema:name", ja), ("law_num", "schema:identifier", str),
        ("revision", "schema:version", str),
        ("in_force_since", "eli:first_date_entry_in_force", lambda value: typed(iso_date(value), "xsd:date")),
    ):
        if field in law:
            node[predicate] = convert(law[field])
    see_also = [iri(uri) for kind, _, uri in law_links(law["law_id"]) if kind not in ("wikidata", "dbpedia_ja")]
    same_as = [iri(uri) for kind, _, uri in law_links(law["law_id"]) if kind in ("wikidata", "dbpedia_ja")]
    if law["law_id"] in LAW_NOTES:
        note = LAW_NOTES[law["law_id"]]
        node["rdfs:comment"] = ja(note["note"])
        see_also.append(iri(note["source"]))
    if same_as:
        node["schema:sameAs"] = same_as
    if see_also:
        node["rdfs:seeAlso"] = see_also
    return node


def target(row):
    # The offsets address this copy of the sentence, not the whole e-Gov page.
    sentence = row["sentence"]
    source = {"@type": "schema:CreativeWork", "schema:text": ja(sentence)}
    if "source" in row:
        source["dcterms:source"] = iri(row["source"])
    selectors = []
    correct_span = (
        "age_text" in row and {"start", "end"} <= row.keys()
        and 0 <= row["start"] < row["end"] <= len(sentence)
        and sentence[row["start"]:row["end"]] == row["age_text"]
    )
    if "age_text" in row:
        find = {"@type": "oa:TextQuoteSelector", "oa:exact": row["age_text"]}
        if correct_span:
            start, end = row["start"], row["end"]
            if start:
                find["oa:prefix"] = sentence[max(0, start - 24):start]
            if end < len(sentence):
                find["oa:suffix"] = sentence[end:end + 24]
        selectors.append(find)
    if "start" in row or "end" in row:
        position = {"@type": "oa:TextPositionSelector"}
        for field in ("start", "end"):
            if field in row:
                position["oa:" + field] = row[field]
        selectors.append(position)
    result = {"@type": "oa:SpecificResource", "oa:hasSource": source}
    if selectors:
        result["oa:hasSelector"] = selectors
    return result


def condition_node(settings, row):
    node = resource(row["uri"], ["ns:AgeCondition", "oa:Annotation"], **{
        "schema:isPartOf": iri(settings.url(settings.law_path(row["law_id"])) + "#legislation"),
        "schema:identifier": row["no"],
        "schema:position": row["place_order"],
    })
    for field, (term, _, _, _) in LOCAL_FIELDS.items():
        if field not in row:
            continue
        value = row[field]
        if field == "relation":
            value = iri(settings.ns + value)
        elif field == "read_with_parent":
            value = {"@list": value}
        node["ns:" + term] = value
    if "source" in row:
        node["dcterms:source"] = iri(row["source"])
    if source := row.get("api_url", row.get("source")):
        node["prov:wasDerivedFrom"] = iri(source)
    if "note" in row:
        node["skos:editorialNote"] = ja(row["note"])
    if "duration" in row:
        node["schema:duration"] = typed(row["duration"], "xsd:duration")
    if "sentence" in row:
        node["oa:hasTarget"] = target(row)
    return node


def page_node(url, title, entity=None):
    node = resource(url, "schema:WebPage", **rdf_metadata(), **{"schema:name": ja(title)})
    if entity:
        node["schema:mainEntity"] = iri(entity)
    return node


def graph(settings, nodes):
    return {"@context": PREFIXES | {"ns": settings.ns}, "@graph": nodes}


def turtle_iri(value):
    if re.match(r"^[a-z][a-z0-9]*:[A-Za-z_][A-Za-z0-9_-]*$", value):
        return value
    if re.search(r'[\x00-\x20<>"{}|^\x5c`]', value):
        raise ValueError(f"Turtle の IRI に使えない文字があります ({value})。")
    return f"<{value}>"


def turtle_term(value, indent):
    if isinstance(value, dict):
        if "@value" in value:
            encoded = turtle_term(value["@value"], indent)
            if "@language" in value:
                return encoded + "@" + value["@language"]
            return encoded + "^^" + turtle_iri(value["@type"])
        if "@list" in value:
            return "(" + " ".join(turtle_term(entry, indent) for entry in value["@list"]) + ")"
        if "@id" in value:
            return turtle_iri(value["@id"])
        return "[\n" + turtle_properties(value, indent + "  ") + "\n" + indent + "]"
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def turtle_properties(node, indent):
    predicates = []
    for key, value in node.items():
        if key == "@id":
            continue
        if key == "@type":
            key = "a"
            items = value if isinstance(value, list) else [value]
            terms = [turtle_iri(item) for item in items]
        else:
            items = value if isinstance(value, list) else [value]
            terms = [turtle_term(item, indent) for item in items]
        if terms:
            predicates.append(indent + key + " " + ", ".join(terms))
    return " ;\n".join(predicates)


def prefixes_turtle(settings):
    return "".join(
        f"@prefix {key}: <{value}> .\n" for key, value in (PREFIXES | {"ns": settings.ns}).items()
    )


def turtle(settings, nodes):
    return prefixes_turtle(settings) + "\n" + "".join(
        turtle_iri(node["@id"]) + "\n" + turtle_properties(node, "  ") + " .\n\n"
        for node in nodes
    )


def html_page(settings, path, title, main, nodes, full=False):
    url = settings.url(path)
    script = json_text(graph(settings, nodes)).replace("<", r"\u003c").rstrip()
    about = f"{title}。{ABOUT}" if title != settings.title else ABOUT
    canonical = "" if path == "404.html" else f'\n<link rel="canonical" href="{escape(url)}">'
    footer = (
        f'<footer>\n<p>{escape(ATTRIBUTION)}{escape(LINKS_NOTE)}</p>\n'
        f'<p>データは {link(CC_BY, "CC BY 4.0")}。'
        f'プログラムは {link(MIT, "MIT")}。</p>\n<p>{escape(SCOPE)}</p>\n</footer>'
    )
    return f"""<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title if title == settings.title else title + "｜" + settings.title)}</title>{canonical}
<meta name="description" content="{escape(about)}">
<meta property="og:url" content="{escape(url)}">
<meta property="og:type" content="website">
<meta property="og:title" content="{escape(title if title == settings.title else title + "｜" + settings.title)}">
<meta property="og:description" content="{escape(about)}">
<meta property="og:image" content="{escape(settings.url("og.png"))}">
<meta name="twitter:card" content="summary_large_image">
<link rel="stylesheet" href="{escape(settings.url("style.css"))}">
<script type="application/ld+json">
{script}
</script>
</head>
<body>
{view.site_header(settings)}
<main{' class="plain"' if not full else ''}>
{'' if full else f'<h1>{escape(title)}</h1>'}
{main}
</main>
{footer}
</body>
</html>
"""


def link(url, label):
    return f'<a href="{escape(url)}">{escape(str(label))}</a>'


def definition_list(entries):
    return "<dl>\n" + "\n".join(f"<dt>{escape(label)}</dt><dd>{value}</dd>" for label, value in entries) + "\n</dl>"


def links_list(links):
    return "<ul>\n" + "\n".join(f"<li>{entry}</li>" for entry in links) + "\n</ul>"


def home(settings):
    return "<nav>" + link(settings.url(), "表紙") + "</nav>"


def location_label(row):
    label = ""
    for field, unit in (("article", "条"), ("paragraph", "項"), ("item", "号")):
        if field in row:
            number, *branches = row[field].split("_")
            label += "第" + number + unit + "".join("の" + branch for branch in branches)
    for field in ("subitem1", "subitem2"):
        if field in row:
            label += "・" + row[field]
    if row.get("in_table"):
        label += "（表）"
    return label


def age_label(row):
    label = f'{row["age"]}歳'
    if row.get("months"):
        label += f'{row["months"]}か月'
    return label


def law_label(law):
    return law.get("law", law["law_id"])


def quote_html(row):
    if "sentence" not in row:
        return ""
    sentence = row["sentence"]
    start, end = row.get("start"), row.get("end")
    if (type(start) is int and type(end) is int and 0 <= start < end <= len(sentence)
            and sentence[start:end] == row.get("age_text")):
        text = escape(sentence[:start]) + "<mark>" + escape(sentence[start:end]) + "</mark>" + escape(sentence[end:])
    else:
        text = escape(sentence)
    cite = f' cite="{escape(row["source"])}"' if "source" in row else ""
    return f'<blockquote{cite}><p>{text}</p></blockquote>'


def law_condition_html(settings, row):
    entries = []
    if "who" in row:
        entries.append(("誰の（AI 要約）", escape(row["who"])))
    if "for" in row:
        entries.append(("何が決まる（AI 要約）", escape(row["for"])))
    if row.get("exception_in_sentence"):
        entries.append(("例外", "同じ文に例外の記載あり"))
    if "checked" in row:
        entries.append(("照合", escape(CHECKS.get(row["checked"], row["checked"]))))
    if "note" in row:
        entries.append(("判断の理由", escape(row["note"])))
    entries.append(("年齢で引く", link(settings.url(settings.age_path(row["age"]) + ".html"), age_label(row))))
    if "source" in row:
        entries.append(("出典", link(row["source"], "e-Gov の条文")))
    if "api_url" in row:
        entries.append(("法令 API", link(row["api_url"], "同じ版の条文を取得")))
    heading = location_label(row) + "　" + age_label(row)
    heading = escape(heading)
    if "relation" in row:
        relation = row["relation"]
        heading += "　" + link(settings.ns + relation, RELATIONS[relation])
    return (
        f'<article class="condition" id="{escape(row["fragment"])}">\n'
        f'<h2>{heading}</h2>\n{quote_html(row)}\n{definition_list(entries)}\n</article>'
    )


def law_files(root, settings, law, rows, laws_rdf):
    law_id = law["law_id"]
    path = settings.law_path(law_id)
    title = law_label(law)
    distributions = [distribution(settings, path + ext, label, media) for ext, label, media in (
        (".json", "JSON", "application/json"),
        (".jsonld", "JSON-LD", "application/ld+json"),
        (".ttl", "Turtle", "text/turtle"),
    )]
    law_rdf = laws_rdf[law_id]
    nodes = [
        page_node(settings.url(path), title, law_rdf["@id"]), law_rdf,
        *distributions, *relation_nodes(settings),
        *(condition_node(settings, row) for row in rows),
    ]
    info = [("法令 ID", escape(law_id))]
    if "law_num" in law:
        info.append(("法律の番号", escape(law["law_num"])))
    if law["law_id"] in LAW_NOTES:
        note = LAW_NOTES[law["law_id"]]
        info.append(("注意", escape(note["note"]) + link(note["source"], "停止を決めた法律")))
    if law_links(law["law_id"]):
        info.append(("この法律を指すほかのデータ", "　".join(link(uri, label) for kind, label, uri in law_links(law["law_id"]) if kind != "course_of_study")))
    lessons = [link(uri, label) for kind, label, uri in law_links(law["law_id"]) if kind == "course_of_study"]
    if lessons:
        info.append(("学校の授業で", "<br>".join(lessons)))
    if "in_force_since" in law:
        value = iso_date(law["in_force_since"])
        info.append(("この版が効き始めた日", f'<time datetime="{escape(value)}">{escape(value)}</time>'))
    header = (
        f'<div id="legislation">{definition_list(info)}</div>\n'
        f'<p id="version" data-law="{escape(law_id)}" data-revision="{escape(law["revision"])}"><button type="button">いまの e-Gov の版と照らす</button> <span role="status"></span></p>\n'
        f'<script type="module" src="{escape(settings.url("version.js"))}"></script>\n'
        f'<h2>データを受け取る</h2>\n<nav aria-label="法律別の配布物">\n'
        + links_list(link(node["@id"], node["dcterms:title"]["@value"]) for node in distributions)
        + f"\n</nav>\n<h2>年齢の条件 {len(rows):,} 件</h2>\n"
    )
    main = header + "\n" + "\n".join(law_condition_html(settings, row) for row in rows)
    put(root, path + ".html", html_page(settings, path, title, main, nodes))
    save_json(root, path + ".json", {"metadata": settings.metadata(), "law": law, "conditions": rows})
    save_json(root, path + ".jsonld", graph(settings, nodes))
    put(root, path + ".ttl", turtle(settings, nodes))


def list_node(url, slug, title, uris):
    return resource(url + "#" + slug, "schema:ItemList", **{
        "schema:name": ja(title), "schema:numberOfItems": len(uris),
        "schema:itemListElement": [iri(uri) for uri in uris],
    })


def age_text(settings, age, groups):
    """AI や端末で読むための軽い一覧。1 件 1 行で、条文は年齢の前後だけを載せる。"""
    total = sum(len(rows) for rows in groups.values())
    lines = [
        f"# {age} 歳で変わる条文 {total:,} 件（{settings.title}・{settings.reference_date} に効いている法律の本則）", "",
        SCOPE, "「何が決まる」は AI の要約。正しくは条文の頁で確かめる。全部の欄は同じ名の .json にある。",
        "1 行の並び: 法律と場所｜何が決まる｜条文の年齢の前後｜条文の頁", "",
    ]
    for relation in (*RELATIONS, None):
        if relation not in groups:
            continue
        lines.append(f"## {RELATIONS.get(relation, '比べ方なし')}（{relation}）{len(groups[relation]):,} 件")
        for row in view.in_law_order(groups[relation]):
            text, start, end = row["sentence"], row.get("start", 0), row.get("end", 0)
            left, right = max(0, start - 30), min(len(text), end + 30)
            near = ("…" if left else "") + text[left:right] + ("…" if right < len(text) else "")
            stopped = "（施行停止中）" if row["law_id"] in LAW_NOTES else ""
            lines.append("- " + "｜".join((f'{row["law"]}{stopped} {location_label(row)}', row.get("for") or "-", near, row["uri"])))
        lines.append("")
    return "\n".join([*lines, ATTRIBUTION, DATA_LICENSE, ""])


def age_files(root, settings, age, rows, law_info, laws_rdf, summary, ages):
    path = settings.age_path(age)
    page = path + ".html"
    uri = settings.url(page)
    title = f"{age} 歳で変わる条文"
    groups = defaultdict(list)
    for row in rows:
        groups[row.get("relation")].append(row)
    grouped_data = []
    ordered_rows = []
    for relation in (*RELATIONS, None):
        if relation not in groups:
            continue
        listed = groups[relation]
        ordered_rows.extend(listed)
        group = {"count": len(listed), "conditions": listed}
        if relation is not None:
            group["relation"] = relation
        grouped_data.append(group)
    data = distribution(settings, path + ".json", title + "（JSON）", "application/json")
    main = (
        view.age_body(settings, age, groups, ages, location_label, quote_html)
        + f'<p class="files">{link(data["@id"], f"{age} 歳の条件を JSON で受け取る")}　{link(settings.url(path + ".txt"), "軽い一覧（文字だけ）")}</p>'
    )
    items = list_node(uri, "conditions", title, [row["uri"] for row in ordered_rows])
    nodes = [
        page_node(uri, title, items["@id"]), items, data,
    ]
    put(root, page, html_page(settings, page, title, main, nodes, full=True))
    save_json(root, path + ".json", {"metadata": settings.metadata(), **summary, "groups": grouped_data})
    put(root, path + ".txt", age_text(settings, age, groups))


def vocabulary(settings):
    nodes = [
        page_node(settings.url("ns"), "用語集"),
        resource("ns:AgeCondition", "rdfs:Class", **{
            "rdfs:label": ja("年齢の条件"),
            "rdfs:comment": ja("法律の本則から取り出した、年齢の条件一か所。"),
            "rdfs:subClassOf": iri("oa:Annotation"), "rdfs:isDefinedBy": iri(settings.url("ns")),
        }),
        *relation_nodes(settings),
    ]
    for term, label, description, range_ in LOCAL_FIELDS.values():
        nodes.append(resource("ns:" + term, "rdf:Property", **{
            "rdfs:label": ja(label), "rdfs:comment": ja(description),
            "rdfs:domain": iri("ns:AgeCondition"), "rdfs:range": iri(range_),
            "rdfs:isDefinedBy": iri(settings.url("ns")),
        }))
    return nodes


def vocabulary_files(root, settings):
    relation_html = "\n".join(
        f'<dt id="{escape(key)}"><code>{escape(key)}</code></dt><dd>{escape(label)}</dd>'
        for key, label in RELATIONS.items()
    )
    metadata_html = "\n".join(
        f'<dt id="{escape(term)}"><code>{escape(term)}</code> {escape(label)}</dt>'
        f'<dd>{escape(description)}</dd>'
        for term, label, description, _ in LOCAL_FIELDS.values()
    )
    roles = definition_list((key, escape(label)) for key, label in ROLES.items())
    checks = definition_list((key, escape(label)) for key, label in CHECKS.items())
    main = f'''{home(settings)}
<section aria-labelledby="relations">
<h2 id="relations">比べ方</h2>
<p>{escape(INTERPRETATION)}</p>
<dl>{relation_html}</dl>
</section>
<section>
<h2>条件とその欄</h2>
<dl><dt id="AgeCondition"><code>AgeCondition</code> 年齢の条件</dt>
<dd>法律の本則から取り出した、年齢の条件一か所。</dd>
{metadata_html}
</dl>
<p>年齢の長さは <code>xsd:duration</code> で表します。18 年は <code>P18Y</code>、11 か月は <code>P11M</code>、1 年 6 か月は <code>P1Y6M</code> です。</p>
<p>字の位置は条文の一文の中を Unicode の符号位置で数えます。開始は 0 から数え、終了の位置の字は範囲に含みません。</p>
</section>
<section><h2>行の役割</h2>{roles}</section>
<section><h2>照合結果</h2>{checks}</section>
<p>{link(settings.url("ns.ttl"), "語彙の Turtle")}・{link(settings.url("shapes.ttl"), "SHACL")}</p>'''
    nodes = vocabulary(settings)
    put(root, "ns.html", html_page(settings, "ns", "用語集", main, nodes))
    put(root, "ns.ttl", turtle(settings, nodes))


def shape_file(root, settings):
    relation_values = " ".join("ns:" + key for key in RELATIONS)
    metadata = resource(settings.url("shapes.ttl"), "schema:CreativeWork", **rdf_metadata(), **{
        "dcterms:title": ja("年齢の条件の SHACL"),
    })
    content = f'''<#Condition> a sh:NodeShape ;
  sh:targetClass ns:AgeCondition ;
  sh:nodeKind sh:IRI ;
  sh:class oa:Annotation ;
  sh:property [ sh:path schema:isPartOf ; sh:minCount 1 ; sh:maxCount 1 ; sh:class schema:Legislation ] ;
  sh:property [ sh:path schema:identifier ; sh:minCount 1 ; sh:maxCount 1 ; sh:datatype xsd:integer ] ;
  sh:property [ sh:path schema:position ; sh:minCount 1 ; sh:maxCount 1 ; sh:datatype xsd:integer ; sh:minInclusive 1 ] ;
  sh:property [ sh:path ns:article ; sh:maxCount 1 ; sh:datatype xsd:string ] ;
  sh:property [ sh:path ns:paragraph ; sh:minCount 1 ; sh:maxCount 1 ; sh:datatype xsd:string ] ;
  sh:property [ sh:path ns:years ; sh:minCount 1 ; sh:maxCount 1 ; sh:datatype xsd:integer ; sh:minInclusive 0 ] ;
  sh:property [ sh:path ns:months ; sh:maxCount 1 ; sh:datatype xsd:integer ; sh:minInclusive 0 ; sh:maxInclusive 11 ] ;
  sh:property [ sh:path ns:relation ; sh:minCount 1 ; sh:maxCount 1 ; sh:in ( {relation_values} ) ; sh:class skos:Concept ] ;
  sh:property [ sh:path schema:duration ; sh:maxCount 1 ; sh:datatype xsd:duration ; sh:pattern "^P([0-9]+Y([0-9]+M)?|[0-9]+M)$" ] ;
  sh:property [ sh:path dcterms:source ; sh:minCount 1 ; sh:maxCount 1 ; sh:nodeKind sh:IRI ] ;
  sh:property [ sh:path prov:wasDerivedFrom ; sh:minCount 1 ; sh:maxCount 1 ; sh:nodeKind sh:IRI ] ;
  sh:property [ sh:path oa:hasTarget ; sh:minCount 1 ; sh:maxCount 1 ; sh:node <#Target> ] ;
  sh:sparql <#ExactSpan> .

<#Target> a sh:NodeShape ;
  sh:class oa:SpecificResource ;
  sh:property [ sh:path oa:hasSource ; sh:minCount 1 ; sh:maxCount 1 ; sh:node <#Sentence> ] ;
  sh:property [ sh:path oa:hasSelector ; sh:minCount 2 ; sh:maxCount 2 ; sh:xone ( <#Quote> <#Position> ) ] ;
  sh:property [ sh:path oa:hasSelector ; sh:qualifiedValueShape <#Quote> ; sh:qualifiedMinCount 1 ; sh:qualifiedMaxCount 1 ] .

<#Sentence> a sh:NodeShape ;
  sh:property [ sh:path schema:text ; sh:minCount 1 ; sh:maxCount 1 ; sh:datatype rdf:langString ; sh:languageIn ( "ja" ) ] .

<#Quote> a sh:NodeShape ;
  sh:class oa:TextQuoteSelector ;
  sh:property [ sh:path oa:exact ; sh:minCount 1 ; sh:maxCount 1 ; sh:datatype xsd:string ; sh:minLength 1 ] .

<#Position> a sh:NodeShape ;
  sh:class oa:TextPositionSelector ;
  sh:property [ sh:path oa:start ; sh:minCount 1 ; sh:maxCount 1 ; sh:datatype xsd:integer ; sh:minInclusive 0 ; sh:lessThan oa:end ] ;
  sh:property [ sh:path oa:end ; sh:minCount 1 ; sh:maxCount 1 ; sh:datatype xsd:integer ; sh:minInclusive 1 ] .

<#ExactSpan> a sh:SPARQLConstraint ;
  sh:message "一文の指定範囲と年齢の引用が一致しません。"@ja ;
  sh:select """
    PREFIX oa: <{PREFIXES["oa"]}>
    PREFIX schema: <{PREFIXES["schema"]}>
    SELECT $this WHERE {{
      $this oa:hasTarget ?target .
      ?target oa:hasSource/schema:text ?sentence ; oa:hasSelector ?quote, ?position .
      ?quote oa:exact ?exact .
      ?position oa:start ?start ; oa:end ?end .
      FILTER (?end > STRLEN(STR(?sentence)) ||
              STR(?exact) != SUBSTR(STR(?sentence), ?start + 1, ?end - ?start))
    }}
  """ .
'''
    shapes_base = f'@base <{settings.url("shapes.ttl")}> .\n'
    put(root, "shapes.ttl", shapes_base + turtle(settings, [metadata]) + content)


def sparql_examples(settings):
    head = f"PREFIX ns: <{settings.ns}>\nPREFIX schema: <https://schema.org/>\nPREFIX oa: <http://www.w3.org/ns/oa#>\nPREFIX dcterms: <http://purl.org/dc/terms/>\n"
    return (
        ("18 歳に満たない人の決まりを、法律の名前つきで", head + """
SELECT ?法律 ?何が決まる ?条文 ?出典 WHERE {
  ?条件 ns:years 18 ;
        ns:relation ns:lessThan ;
        schema:isPartOf/schema:name ?法律 ;
        oa:hasTarget/oa:hasSource/schema:text ?条文 ;
        dcterms:source ?出典 .
  OPTIONAL { ?条件 ns:aiFor ?何が決まる }
}
ORDER BY ?法律"""),
        ("年齢の条件が多い法律と、その Wikidata の項目", head + """
SELECT ?法律 (COUNT(?条件) AS ?件数) ?項目 WHERE {
  ?条件 a ns:AgeCondition ; schema:isPartOf ?l .
  ?l schema:name ?法律 .
  OPTIONAL { ?l schema:sameAs ?項目 }
}
GROUP BY ?法律 ?項目
ORDER BY DESC(?件数)"""),
        ("20 歳と 18 歳の両方が出てくる法律", head + """
SELECT ?法律 (COUNT(DISTINCT ?a) AS ?十八歳) (COUNT(DISTINCT ?b) AS ?二十歳) WHERE {
  ?a ns:years 18 ; schema:isPartOf ?l .
  ?b ns:years 20 ; schema:isPartOf ?l .
  ?l schema:name ?法律 .
}
GROUP BY ?法律
ORDER BY ?法律"""),
        ("学習指導要領の文の URI から年齢の条件へ", head + """PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?法律 ?年齢 ?条文 ?出典 WHERE {
  ?l rdfs:seeAlso <https://w3id.org/jp-cos/8323233211400000> ;
     schema:name ?法律 .
  ?条件 schema:isPartOf ?l ;
        ns:years ?年齢 ;
        oa:hasTarget/oa:hasSource/schema:text ?条文 ;
        dcterms:source ?出典 .
}
ORDER BY ?年齢"""),
        ("「歳」でなく「年」と書く条文", head + """
SELECT ?法律 ?年齢 ?条文 ?出典 WHERE {
  ?条件 ns:writtenWith "年" ;
        ns:years ?年齢 ;
        schema:isPartOf/schema:name ?法律 ;
        oa:hasTarget/oa:hasSource/schema:text ?条文 ;
        dcterms:source ?出典 .
}
ORDER BY ?法律 ?年齢"""),
    )


def text_files(root, settings, counts, age_stats, urls):
    number = 18 if 18 in age_stats else next(iter(age_stats), None)
    example = "この版に年齢の一覧に載る条件はありません。"
    if number is not None:
        path = settings.age_path(number)
        example = (
            f"{number}歳を引くには {settings.url(path + '.txt')} を読む（1 件 1 行の軽い一覧）。数字を替えると別の年齢になる。"
            f"全部の欄が要る時は {settings.url(path + '.json')} を読む。"
            f"頁は {settings.url(path + '.html')} 。"
            "groups の relation ごとに並ぶ conditions から、uri で法律の頁の該当箇所へ戻れる。"
            "months が 0 でない行も age の年の頁に載る。"
        )
    changes = "".join(f"- {settings.url('changes/' + c['date'] + '.json')} {changes_page.title(c)}（条文の前と後・頁は同じ名の .html）\n" for c in changes_page.load())
    llms = f"""# {settings.title}

> {settings.reference_date} を基準日とした、法律の本則に書かれた年齢条件のデータ。

入力 {counts["input"]:,} 行（{counts["input_laws"]:,} 法律）。条件 {counts["conditions"]:,} 件（{counts["laws"]:,} 法律、{counts["ages"]:,} 種類の年）。条件に数えなかった行 {counts["excluded"]:,} 件。原文で読み直して決めた行 {counts["decisions"]:,} 件は、入力行の内数。

## URL

- {settings.url(settings.snapshot + "age/index.html")} 年齢の一覧
- {settings.url(settings.snapshot + "law/index.html")} 法律の一覧
- {settings.url(settings.data_path())} 一括配布
- {settings.url(settings.data_path("conditions.jsonld"))} 条件の JSON-LD
- {settings.url(settings.data_path("conditions.ttl"))} 条件の Turtle
- {settings.url("ns.html")} 語彙と比べ方
{changes}- {settings.url("lesson.html")} 学習指導要領の文から、名前が出る法律の年齢の条件へ（学習指導要領LOD とのつながりの例）
- {settings.url("shapes.ttl")} SHACL

法律の頁は {settings.url(settings.snapshot + "law/<law_id>.html")} 。
条件の URI は {settings.url(settings.snapshot + "law/<law_id>#a<article>-p<paragraph>[-i<item>[-s<subitem1>[-t<subitem2>]]]-n<場所内の順>")} 。
条件に数えなかった行も場所内の順に含む。ASCII の英数字とアンダースコアだけから成る場所の値はそのまま、それ以外は ~ の後に UTF-8 バイトの小文字の十六進表記をつなぐ。

例 {example}

## 見た範囲

{SCOPE}
{INTERPRETATION}
who と for は AI の要約。出典の source は e-Gov の版を固定した条文の頁。api_url で同じ版と要素のデータを取得できる。

{ATTRIBUTION}
{LINKS_NOTE}
{DATA_LICENSE}
{PROGRAM}
"""
    put(root, "llms.txt", llms)
    namespace = "http://www.sitemaps.org/schemas/sitemap/0.9"
    ET.register_namespace("", namespace)
    sitemap = ET.Element(f"{{{namespace}}}urlset")
    sitemap.append(ET.Comment(f" {ATTRIBUTION}{DATA_LICENSE}{SCOPE}{PROGRAM} "))
    for url in sorted(urls):
        entry = ET.SubElement(sitemap, f"{{{namespace}}}url")
        ET.SubElement(entry, f"{{{namespace}}}loc").text = url
    ET.indent(sitemap)
    put(root, "sitemap.xml", ET.tostring(sitemap, encoding="utf-8", xml_declaration=True).decode("utf-8") + "\n")


def catalog_pages(root, settings, totals, ages, laws, laws_rdf, distributions, first_rows):
    age_path = settings.snapshot + "age/index.html"
    law_path = settings.snapshot + "law/index.html"
    data_path = settings.data_path()
    groups = defaultdict(list)
    for row in first_rows:
        groups[row["relation"]].append(row)
    soon = "".join(f'<p class="soon">{link(settings.url("changes/" + c["date"] + ".html"), changes_page.title(c) + "を見る")}</p>' for c in changes_page.load())
    main = (
        f'<div class="top"><h1>何歳で何が変わるかを、法律の条文で見る。</h1><p>いまの日本の法律 {totals["laws"]:,} 本から、年齢の条件を 1 か所ずつ取り出しました。全部で {totals["conditions"]:,} 件です。</p>{soon}</div>'
        + view.age_body(settings, first_rows[0]["age"], groups, [(r["age"], r["count"]) for r in ages], location_label, quote_html, "h2")
        + '<div id="dataset">' + view.about(settings, totals) + "</div>"
    )
    data = dataset(settings, distributions)
    page = page_node(settings.url(), settings.title, data["@id"])
    put(root, "index.html", html_page(settings, "", settings.title, main, [page, data, *distributions], full=True))
    put(root, "ai.html", html_page(settings, "ai.html", "AI から使う", view.ai_body(settings), [
        page_node(settings.url("ai.html"), "AI から使う"),
    ]))

    lists = (
        (age_path, "年齢の一覧", "ages", ages, lambda record: f'{record["age"]}歳',
         lambda record: f'（{record["count"]:,} 件）', []),
        (law_path, "法律の一覧", "laws", laws, law_label,
         lambda record: f'（{record["law_num"]}、{record["count"]:,} 件）' if "law_num" in record
         else f'（{record["count"]:,} 件）', list(laws_rdf.values())),
    )
    for path, title, slug, entries, label, detail, extra in lists:
        uri = settings.url(path)
        items = list_node(uri, slug, title, [entry["url"] for entry in entries])
        entries_html = links_list(
            link(entry["url"], label(entry)) + escape(detail(entry)) for entry in entries
        )
        main = f'<div id="{slug}">{entries_html}</div>'
        put(root, path, html_page(settings, path, title, main, [
            page_node(uri, title, items["@id"]), items, *extra,
        ]))

    main = (
        f'<p class="lead">{escape(settings.reference_date)} に効いている法律の本則から、年齢の条件 {totals["conditions"]:,} 件を取り出したデータです。'
        f'もとは e-Gov 法令検索の条文で、法律 {totals["laws"]:,} 本に当たります。表計算で開くなら CSV、プログラムで使うなら JSON、ほかのデータとつなぐなら JSON-LD か Turtle を選んでください。</p>\n'
        f'<p>年齢の書き方は {totals["conditions"] + totals["excluded"]:,} か所ありました。このうち {totals["excluded"]:,} か所は、ほかの条文の読み替えや制度の名前の一部なので、条件に数えていません。'
        f'2 つの方法の読みが割れるなどした {totals["decisions"]:,} か所は、条文を読み直して決めました。</p>\n'
        '<h2>データ</h2>\n' + links_list(
            link(node["@id"], node["dcterms:title"]["@value"]) for node in distributions
        ) + '\n<h2>語彙と案内</h2>\n' + links_list(
            link(settings.url(path), title) for path, title in (
                ("ns.html", "言葉と比べ方の説明"), ("ns.ttl", "語彙（Turtle）"),
                ("shapes.ttl", "データの形の検査（SHACL）"), ("llms.txt", "データを読むための案内（llms.txt）"),
                ("sparql.html", "ブラウザーの中で SPARQL を試す"), ("sitemap.xml", "サイトマップ（XML）"),
            )
        )
    )
    page = page_node(settings.url(data_path), "データを受け取る", data["@id"])
    put(root, data_path, html_page(settings, data_path, "データを受け取る", main, [page, data, *distributions]))


def render(root, settings, rows):
    conditions = [row for row in rows if row["role"] == "condition"]
    exclusions = [row for row in rows if row["role"] != "condition"]
    decisions = [row for row in rows if row.get("checked") == "decided"]
    by_law, by_age = defaultdict(list), defaultdict(list)
    for row in conditions:
        by_law[row["law_id"]].append(row)
        by_age[row["age"]].append(row)
    laws = {
        key: law_metadata(by_law[key]) | {"count": len(by_law[key]), "url": settings.url(settings.law_path(key)), "links": LAW_LINKS.get(key, {})}
        for key in sorted(by_law)
    }
    laws_rdf = {key: law_node(settings, law) for key, law in laws.items()}
    ages = {}
    for age in sorted(by_age):
        relations = Counter(row.get("relation") for row in by_age[age])
        ages[age] = {
            "age": age, "count": len(by_age[age]), "by_relation": {key: relations[key] for key in RELATIONS},
            "url": settings.url(settings.age_path(age) + ".html"),
        }
    pension = Counter(row["law_id"] for row in conditions if "年金の額の改定" in row["law"])
    totals = {
        "pension_laws": len(pension), "pension_rows": sum(pension.values()),
        "input": len(rows), "input_laws": len({row["law_id"] for row in rows}),
        "conditions": len(conditions), "excluded": len(exclusions), "decisions": len(decisions),
        "laws": len(laws), "ages": len(ages),
    }
    for law_id, law in laws.items():
        law_files(root, settings, law, by_law[law_id], laws_rdf)
    for age, summary in ages.items():
        age_files(root, settings, age, by_age[age], laws, laws_rdf, summary, [(r["age"], r["count"]) for r in ages.values()])

    distributions = [
        distribution(settings, settings.data_path(name), label, media)
        for name, (label, media) in DATA_FILES.items()
    ]
    catalog_pages(root, settings, totals, list(ages.values()), list(laws.values()), laws_rdf, distributions, by_age[18])
    for name, records in (
        ("conditions.csv", conditions), ("not-conditions.csv", exclusions), ("decisions.csv", decisions),
    ):
        save_csv(root, settings.data_path(name), records, settings)
    by_no = {row["no"]: row for row in rows}
    save_csv(root, settings.data_path("sample.csv"), [by_no[item["no"]] | {
        "relation": item["relation"], "relation_fits_text": item["relation_fits_text"], "is_condition": item["is_condition"],
    } for item in SAMPLE["rows"]], settings, ("relation_fits_text", "is_condition"))
    for name, entries in (("ages", ages), ("laws", laws)):
        save_json(root, settings.data_path(name + ".json"), {
            "metadata": settings.metadata(), "counts": totals, name: list(entries.values()),
        })

    nodes = [
        dataset(settings, distributions, conditions), *distributions, *relation_nodes(settings),
        *laws_rdf.values(), *(condition_node(settings, row) for row in conditions),
    ]
    save_json(root, settings.data_path("conditions.jsonld"), graph(settings, nodes))
    put(root, settings.data_path("conditions.ttl"), turtle(settings, nodes))
    vocabulary_files(root, settings)
    shape_file(root, settings)
    urls = [
        settings.url(), settings.url("ai.html"), settings.url("sparql.html"), settings.url("ns"), settings.url(settings.data_path()),
        settings.url(settings.snapshot + "age/index.html"), settings.url(settings.snapshot + "law/index.html"),
        *(entry["url"] for entry in ages.values()), *(entry["url"] for entry in laws.values()),
    ]
    put(root, "sparql.html", html_page(settings, "sparql.html", "SPARQL を試す", sparql_page.content(
        settings.data_path("conditions.ttl"), "、約 2MB", sparql_examples(settings),
        "手元の道具で使う時は " + link(settings.url(settings.data_path("conditions.ttl")), "Turtle") + " を受け取ってください。",
    ), [page_node(settings.url("sparql.html"), "SPARQL を試す")]))
    sparql_page.assets(root)
    put(root, "version.js", Path(__file__).with_name("version.js").read_text(encoding="utf-8"))
    urls.append(settings.url("lesson.html"))
    put(root, "lesson.html", html_page(settings, "lesson.html", lesson_page.TITLE, lesson_page.content(
        laws.values(), by_law,
        lambda name, listed: view.block(name, "", listed, lambda row: view.row_html(row, location_label(row), quote_html(row), view.age_words(row)), "h3", "other"),
        settings.url("sparql.html"),
    ), [page_node(settings.url("lesson.html"), lesson_page.TITLE)]))
    for change in changes_page.load():
        path = f"changes/{change['date']}"
        name = changes_page.title(change)
        urls.append(settings.url(path + ".html"))
        save_json(root, path + ".json", {"metadata": {**settings.metadata(), "compared_with": settings.reference_date}, **change})
        put(root, path + ".html", html_page(settings, path + ".html", name, changes_page.content(change, settings.reference_date), [
            page_node(settings.url(path + ".html"), name),
        ]))
    text_files(root, settings, totals, ages, urls)
    put(root, "404.html", html_page(settings, "404.html", "頁が見つかりません", home(settings), [
        page_node(settings.url("404.html"), "頁が見つかりません"),
    ]))
    put(root, ".nojekyll", "")
    (root / "og.png").write_bytes(Path(__file__).with_name("og.png").read_bytes())
    put(root, "style.css", (Path(__file__).with_name("style.css")).read_text(encoding="utf-8"))


def published_paths(output, settings):
    """Recover only previously generated age and law files from the snapshot indexes."""
    paths = set()
    for name, field, pattern, get_path, extensions in (
        ("ages", "age", r"[0-9]+", settings.age_path, (".html", ".json", ".txt")),
        ("laws", "law_id", r"[A-Za-z0-9]+", settings.law_path, (".html", ".json", ".jsonld", ".ttl")),
    ):
        index = output / settings.data_path(name + ".json")
        if index.is_file():
            records = json.loads(index.read_text(encoding="utf-8"))[name]
            for record in records:
                token = str(record[field])
                if re.fullmatch(pattern, token):
                    paths.update(get_path(token) + ext for ext in extensions)
    return paths


def build(input_path, config_path, output):
    settings = Settings.load(config_path)
    rows = list(numbered_rows(input_path, settings))
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".ages-", dir=output.parent) as staging:
        stage = Path(staging)
        render(stage, settings, rows)
        files = sorted(file.relative_to(stage) for file in stage.rglob("*") if file.is_file())
        obsolete = published_paths(output, settings) - {path.as_posix() for path in files}
        for path in files:
            destination = output / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            (stage / path).replace(destination)
        for path in sorted(obsolete):
            (output / path).unlink(missing_ok=True)
    return len(files)


def main():
    parser = argparse.ArgumentParser(description="法律の年齢条件を静的な配布物に書き出す")
    parser.add_argument("--input", type=Path, default=ROOT / "input/rows.jsonl")
    parser.add_argument("--config", type=Path, default=ROOT / "config.json")
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    print(f"{build(args.input, args.config, args.output):,} ファイル")


if __name__ == "__main__":
    main()
