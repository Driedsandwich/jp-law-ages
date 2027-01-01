"""先の日付で変わる年齢の頁。入力は input/changes/<日付>.json（条文の前と後を並べた物）。"""
import json
import re
from difflib import SequenceMatcher
from html import escape
from pathlib import Path

NUMBER = "[〇一二三四五六七八九十百]+"
WORD = re.compile(rf"{NUMBER}歳(?:に達する日以後の最初の三月三十一日|未満|以上)?|百[一-九十]+|（(?:婚姻の|届出を)[^）]*）|配偶者|.", re.S)
PLACE = (("article", "条"), ("paragraph", "項"), ("item", "号"))


def load(folder=Path(__file__).parent / "input/changes"):
    return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(folder.glob("*.json"))]


def date_label(date):
    year, month, day = map(int, date.split("-"))
    return f"{year} 年 {month} 月 {day} 日"


def title(change):
    return f"{date_label(change['date'])}に変わる年齢"


def place(row):
    label = ""
    for key, unit in PLACE:
        if row[key]:
            head, *branches = row[key].split("_")
            label += f"第{head}{unit}" + "".join(f"の{branch}" for branch in branches)
    return label


def marked(text, other, gone):
    """もう片方に無い語に印を付ける。置き替わる語は黄色の印、ただ消える語は取り消し線。"""
    mine, theirs = WORD.findall(text), WORD.findall(other)
    parts = []
    for kind, start, end, first, last in SequenceMatcher(None, mine, theirs, autojunk=False).get_opcodes():
        if start < end:
            words = escape("".join(mine[start:end]))
            tag = "del" if gone and first == last else "mark"
            parts.append(words if kind == "equal" else f"<{tag}>{words}</{tag}>")
    return "".join(parts)


def quotes(sentences, others, source, label, gone):
    if not sentences:
        return f'<div><p class="when">{escape(label)}</p><p class="none">この文は無くなります。</p></div>'
    body = "".join(f"<p>{marked(text, others[i] if i < len(others) else '', gone)}</p>" for i, text in enumerate(sentences))
    return (f'<div><p class="when">{escape(label)}</p><blockquote cite="{escape(source)}">{body}</blockquote>'
            f'<p class="go"><a href="{escape(source)}">e-Gov で条文を開く</a></p></div>')


def content(change, reference_date):
    day = date_label(change["date"])
    parts = [f'<p>{escape(date_label(reference_date))}の条文と、{escape(day)}に効き始める条文を比べました。法律の本則で、年齢の条件が変わる所です。</p>',
             '<ol class="topics">' + "".join(f'<li><a href="#t{n}">{escape(t["title"])}</a></li>' for n, t in enumerate(change["topics"], 1)) + "</ol>"]
    for n, topic in enumerate(change["topics"], 1):
        rows = "".join(
            f'<li><details><summary><span class="law">{escape(row["law"])}</span> <span class="place">{escape(place(row))}</span></summary>'
            + '<div class="sides">' + quotes(row["before"], row["after"], row["source_before"], "いま", True)
            + quotes(row["after"], row["before"], row["source_after"], f"{day}から", False) + "</div></details></li>"
            for row in topic["laws"])
        parts.append(
            f'<section class="change" id="t{n}"><h2>{escape(topic["title"])}</h2>'
            f'<dl><div><dt>いま</dt><dd>{escape(topic["before"])}</dd></div><div><dt>{escape(day)}から</dt><dd>{escape(topic["after"])}</dd></div></dl>'
            f'<p>{escape(topic["note"])}</p><p><b>いつから当たるか</b>　{escape(topic["since"])}</p><ul class="rows">{rows}</ul></section>')
    parts.append(
        '<section><h2>この頁の見方</h2><p>題と短い説明は、条文を読んで付けた物です。判断には条文を使ってください。条文の中の黄色の印は替わる語、取り消し線は無くなる語です。'
        'この日までに法律がまた改められると、中身が変わることがあります。</p>'
        f'<p>{escape(change["note"])}</p>'
        '<p>年齢は同じで文のほかの所だけが変わる条文、条の番号だけが動く条文、新しくできる条文は入れていません。</p>'
        f'<p><a href="{escape(change["date"])}.json">この頁のデータ（JSON）</a></p></section>')
    return "\n".join(parts)
