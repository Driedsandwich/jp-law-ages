"""新しい基準日の抜き出しに、前の版で読んだ結果を引き継ぐ。一文が変わった所だけを、読み直す一覧に分ける。

使い方: python3 -I carry_over.py <e-Gov の一括 XML の zip> <基準日 YYYYMMDD> <extract.py の出力> <前の版の rows.jsonl> <出す rows.jsonl> <出す 読み直す一覧.jsonl>

引き継ぐのは、同じ法律で、年齢の書かれた一文が 1 字も変わらない行だけ。条の番号だけが動いた行も引き継ぐ。
読み直す一覧に入った行は、誰の・何が決まるを空けたまま出す。条文を読んで埋めてから build.py に渡す。
"""
import json
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import extract  # noqa: E402

SHORT = {"Part": "Pa", "Chapter": "Ch", "Section": "Se", "Subsection": "Ss", "Division": "Di",
         "Article": "At", "Paragraph": "Pr", "Item": "It"}
DEPTH = ("Article", "Paragraph", "Item")
PLACE = (*extract.PLACE.values(), "in_table")
READ = ("relation", "role", "who", "for", "checked", "note", "read_with_parent")


def places(node, path=(), key=(None, None, None)):
    """(条, 項, 号) の番号 → 上からの道"""
    for child in node:
        num = child.get("Num")
        if child.tag not in SHORT or num is None:
            yield from places(child, path, key)
            continue
        here, now = (*path, (child.tag, num)), key
        if child.tag in DEPTH:
            i = DEPTH.index(child.tag)
            now = (*key[:i], num, None, None)[:3]
            yield now, here
        yield from places(child, here, now)


def references(archive, laws, law_ids):
    for law_id in law_ids:
        name = laws[law_id][1]
        root = ET.fromstring(archive.read(name))
        yield law_id, (root.findtext("LawNum"), Path(name).stem, dict(places(next(root.iter("MainProvision")))))


def add_source(row, number, revision, table):
    path = table[row.get("article"), row.get("paragraph"), row.get("item")]
    anchor = "-".join(["Mp", *(f"{SHORT[tag]}_{num}" for tag, num in path)])
    row.update(law_num=number, revision=revision, anchor=anchor,
               elm="-".join(["MainProvision", *(f"{tag}_{num}" for tag, num in path if tag in DEPTH)]),
               source=f"https://laws.e-gov.go.jp/law/{row['law_id']}/{revision.split('_', 1)[1]}#{anchor}")


def spot(row):
    return tuple(row.get(key) for key in ("law_id", "sentence", "start", *PLACE))


def choose(row, candidates, nth, twins):
    """同じ場所の行を先に採る。同じ場所に同じ文が並ぶ時は、数が前の版と同じなら並びの順で対にする。場所が動いた時は、読みが全部同じ時だけ引き継ぐ。"""
    same_place = [c for c in candidates if spot(c) == spot(row)]
    if len(same_place) == twins:
        return same_place[nth]
    pool = same_place or candidates
    if pool and all(all(c.get(k) == pool[0].get(k) for k in READ) for c in pool):
        return pool[0]
    return None


def read_rows(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line]


def write_rows(path, rows):
    Path(path).write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def main(source, day, extracted, previous, out, todo):
    rows, old = read_rows(extracted), defaultdict(list)
    before = read_rows(previous)
    for row in before:
        old[row["law_id"], row["sentence"], row["start"]].append(row)
    with zipfile.ZipFile(source) as archive:
        laws = extract.latest(archive.namelist(), day)
        info = dict(references(archive, laws, sorted({row["law_id"] for row in rows})))
    unread, twins, seen = [], Counter(map(spot, rows)), Counter()
    for row in rows:
        place = spot(row)
        found = choose(row, old.get((row["law_id"], row["sentence"], row["start"]), []), seen[place], twins[place])
        seen[place] += 1
        if found:
            row.update({key: found[key] for key in READ if key in found})
        else:
            row.update({"who": "", "for": "", "checked": "open"})
            unread.append(row)
        add_source(row, *info[row["law_id"]])
    write_rows(out, rows)
    write_rows(todo, unread)
    now = {(row["law_id"], row["sentence"], row["start"]) for row in rows}
    gone = sum((row["law_id"], row["sentence"], row["start"]) not in now for row in before)
    print(f"行 {len(rows)}／引き継いだ {len(rows) - len(unread)}／読み直す {len(unread)}／前の版から消えた {gone}")


if __name__ == "__main__":
    main(*sys.argv[1:])
