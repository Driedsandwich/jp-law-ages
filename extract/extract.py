"""今効いている法律の本則から、年齢の条件を 1 件ずつ取り出す（規則の経路）。

使い方: python3 -I extract.py <e-Gov の一括 XML の zip> <基準日 YYYYMMDD> <出力 jsonl>
"""
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict

DIGITS = {c: i for i, c in enumerate("〇一二三四五六七八九")}
NUM = r"[〇一二三四五六七八九十百]+|[0-9０-９]+"
AGE = re.compile(rf"(満)?({NUM})[歳才](?!入|出|計|児の|費)(?:({NUM})[箇か月カヶ]+月)?")
# 「年齢満十八年以上」のように、歳の字を使わずに年で書いた年齢（公職選挙法・裁判所法・国家公務員法など）。前の語が下のどれかの時だけ年齢と見る。牛と馬の月齢（と畜場法）は外す。
AGE_YEAR = re.compile(rf"(満)?({NUM})年(?!度|法|月|間|前|後|分|改正|を[加減]|以上の牛)(?:({NUM})[箇か月カヶ]+月)?")
AGE_WORD = re.compile(rf"(?:年齢|定年|成年|(?<!発)生後)(?:（[^（）]*）)?(?:が|は、)?(?:(?:{NUM})年を超え)?$")
YEAR_END = re.compile(r"(?:に達(?:する|した)|となる)日(?:以後|の後|後)(?:における)?の?最初の三月三十一日|に達(?:する|した)日の属する(?:年度|学年)の(?:末日|終わり|三月三十一日)|に達(?:する|した)日の属する年度の翌年度")
RULES = [  # 先に当たった物を採る
    ("fiscalYearEndAfterReaching", YEAR_END),
    ("lessThan", re.compile(r"未満|[にニ]満たな|ニ満タ[ザサ]ル|に達しない|に達していない|に達するま[でて]|ニ?(?:満ツル月)?[迄]|に(?:到)?達する(?:日の?|以)?前(?!日)|に達する日の(?:前日|属する月の前月)ま[でて]")),
    ("atLeast", re.compile(r"以上|から(?!起算)|に(?:到)?達し(?:ている|た(?:者|もの|子|児童|組合員|被保険者))")),
    ("atMost", re.compile(r"以下|を超えない")),
    ("upTo", re.compile(r"ま[でて]")),
    ("moreThan", re.compile(r"を超え")),
    ("reached", re.compile(r"に(?:到)?達|ニ[達満]")),
    ("turning", re.compile(r"とな")),
    ("exact", re.compile(r"である|のとき|の者")),
]
LABEL = re.compile(r"(?:以上|未満|以下)(?:の)?(?:人口(?!を)|児童算定額|被保険者均等割額|支給対象児童(?:等)?|児童手当|(?:小学校修了前)?(?:特定)?施設入所等|義務教育終了児童等|保育認定|教育・保育給付認定|小学校(?:修了|就学)前(?:の)?(?:子ども|児童)|三歳未満|保育・教育|国内居住|地域型|限定小規模|退職者(?=[」が又をのと])|加入者等|被保険者(?=均等|」|に)|教育・保育)")
CITED = re.compile(r"未満ノ者ノ(?:飲酒|喫煙)ノ禁止")
PLACE = {"Article": "article", "Paragraph": "paragraph", "Item": "item", "Subitem1": "subitem1", "Subitem2": "subitem2"}


def to_int(text):
    if not re.search("[〇一二三四五六七八九十百]", text):
        return int(text)
    if "十" not in text and "百" not in text:
        return int("".join(str(DIGITS[c]) for c in text))
    total, unit = 0, 0
    for c in text:
        if c in DIGITS:
            unit = DIGITS[c]
        else:
            total += (unit or 1) * {"十": 10, "百": 100}[c]
            unit = 0
    return total + unit


def skip_bracket(text):
    """先頭の（…）を、入れ子ごと飛ばす。閉じていなければそのまま返す。"""
    depth = 0
    for i, c in enumerate(text):
        depth += (c == "（") - (c == "）")
        if depth == 0:
            return text[i + 1:]
    return text


def relation(sentence, end):
    """年齢の直後から読む。挟まった括弧・「又は〇歳」・読み替えの閉じ括弧は飛ばして、比べ方の語を探す。"""
    rest = sentence[end:]
    for _ in range(6):
        for name, rule in RULES:
            if rule.match(rest):
                return name
        if rest.startswith("（"):
            shorter = skip_bracket(rest)
        else:
            shorter = re.sub(rf"^(?:[）」]|(?:又は|若しくは|及び|、)(?:満)?(?:{NUM})[歳才](?:(?:{NUM})[箇か月カヶ]+月)?)", "", rest)
        if shorter == rest:
            break
        rest = shorter
    return "unclassified"


def role(sentence, m):
    if in_replacement(sentence, m.start()):
        return "replacement"
    if CITED.match(sentence, m.end()):
        return "citation"
    return "label" if LABEL.match(sentence, m.end()) else "condition"


def in_replacement(sentence, start):
    """読み替えの文の鍵括弧の中にある年齢か（その法律の条件そのものではない）。"""
    before = sentence[:start]
    return before.count("「") > before.count("」") and bool(re.search("とあるのは|とあり|と読み替え", sentence))


def latest(names, day):
    by_law = defaultdict(list)
    for n in names:
        m = re.search(r"/?([0-9A-Z]{15})_(\d{8})_[^/]*\.xml$", n)
        if m and m[2] <= day:
            by_law[m[1]].append((m[2], n))
    return {law: max(v) for law, v in by_law.items()}


def find_ages(text):
    """(年齢の字の当たり, 書き方) の並び。歳の字が先、年の字が後。"""
    return [(m, "歳") for m in AGE.finditer(text)] + [(m, "年") for m in AGE_YEAR.finditer(text) if AGE_WORD.search(text[:m.start()])]


def records(law_id, since, root):
    main = root.find(".//MainProvision")
    if main is None or root.get("LawType") != "Act":
        return
    parent = {c: p for p in main.iter() for c in p}
    for sent in main.iter("Sentence"):
        text = "".join(sent.itertext())
        hits = find_ages(text)
        if not hits:
            continue
        place, node, table = {}, sent, False
        while node in parent:
            node = parent[node]
            table = table or node.tag == "TableRow"
            if node.tag in PLACE:
                place.setdefault(PLACE[node.tag], node.get("Num"))
        for m, style in hits:
            yield {
                "law_id": law_id, "law": root.findtext(".//LawTitle"), "in_force_since": since, **place,
                "in_table": table, "age": to_int(m[2]), "months": to_int(m[3]) if m[3] else 0, "age_text": m[0], "written_with": style, "full_age": bool(m[1]),
                "relation": relation(text, m.end()), "start": m.start(), "end": m.end(), "sentence": text,
                "role": role(text, m),
                "exception_in_sentence": bool(re.search("この限りでない|を除く", text)),
            }


def main(src, day, out):
    z = zipfile.ZipFile(src)
    laws = latest(z.namelist(), day)
    rows, unread = [], []
    for law_id, (since, name) in sorted(laws.items()):
        try:
            rows += records(law_id, since, ET.fromstring(z.read(name)))
        except ET.ParseError as e:
            unread.append((name, str(e)))
    rows.sort(key=lambda r: r["written_with"] == "年")  # 歳の字の行の番号を、年の字の行を足す前と同じに保つ
    with open(out, "w", encoding="utf-8") as f:
        for i, r in enumerate(rows, 1):
            f.write(json.dumps({"no": i, **r}, ensure_ascii=False) + "\n")
    print("今の版", len(laws), "読めない", len(unread), "件", len(rows), "法律", len({r["law_id"] for r in rows}))
    print(Counter(r["relation"] for r in rows).most_common())
    print(Counter(r["role"] for r in rows), "月つき", sum(r["months"] > 0 for r in rows))
    print("年齢", sorted(Counter(r["age"] for r in rows).items()))


if __name__ == "__main__":
    main(*sys.argv[1:])
