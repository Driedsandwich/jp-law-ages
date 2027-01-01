"""表の画面（年齢の頁・表紙・AI から使う頁）の組み立て。データの計算はしない。"""
import json
from html import escape
from pathlib import Path

FIRST = 5
MAIN = {"lessThan": "{a} 歳に満たない人", "atLeast": "{a} 歳からの人"}
OTHERS = {
    "fiscalYearEndAfterReaching": ("{a} 歳になった年度の終わりまで", "{a} 歳になった後の、最初の 3 月 31 日で区切る決まりです。"),
    "reached": ("{a} 歳になったとき", "その年齢になった時か、なるまでの間で区切る決まりです。"),
    "turning": ("{a} 歳になる日や、これから {a} 歳になる人", "「{a} 歳となる日の前日」や「決められた日までに {a} 歳になる人」のような書き方です。"),
    "exact": ("{a} 歳である年や人", "「1 月 1 日に {a} 歳である年」のように、その年齢の間だけを指します。"),
    "atMost": ("{a} 歳以下の人", "{a} 歳の人も入ります。"),
    "moreThan": ("{a} 歳を超える人", "{a} 歳の人は入りません。"),
    "upTo": ("{a} 歳まで", ""),
    "definedAge": ("定年や役職の上限として決めた年齢", "{a} 歳という年齢そのものを決めている条文です。"),
    "unclassified": ("言い方から分けられなかった条文", "どちらの側かを決めずに、そのまま載せています。"),
}
NAV = (("law/index.html", "法律の名前で引く"), ("data/index.html", "データを受け取る"))
LAW_NOTES = json.loads(Path(__file__).with_name("law_notes.json").read_text(encoding="utf-8"))
HERO = json.loads(Path(__file__).with_name("hero.json").read_text(encoding="utf-8"))


def pick_hero(age, rows):
    """主役の一文。hero.json に番号があればそれ、無ければ短くて言い切る文を選ぶ。"""
    chosen = HERO.get(str(age))
    if chosen is not None:
        return next(r for r in rows if r["no"] == chosen)
    plain = [r for r in rows if not r["in_table"] and not r.get("months") and r["sentence"].endswith("。")]
    good = [r for r in plain if 14 <= len(r["sentence"]) <= 60 and not r["sentence"].startswith(("当該", "前", "その", "ただし", "同"))]
    return min(good or plain or rows, key=lambda r: (len(r["sentence"]), r["no"]))


def hero_quote(row):
    """年齢に印を付けた一文。長い文は年齢の前後だけを抜き、抜いた所を … で示す。"""
    text, start, end = row["sentence"], row["start"], row["end"]
    left, right = (0, len(text)) if len(text) <= 72 else (max(0, start - 30), min(len(text), end + 34))
    return (f'<blockquote cite="{escape(row["source"])}"><p>{"…" if left else ""}{escape(text[left:start])}<mark>{escape(text[start:end])}</mark>'
            f'{escape(text[end:right])}{"…" if right < len(text) else ""}</p></blockquote>')


def site_header(settings, title_tag="p"):
    links = "".join(f'<a href="{escape(settings.url(settings.snapshot + path))}">{label}</a>' for path, label in NAV)
    return (f'<header class="site"><{title_tag} class="brand"><a href="{escape(settings.url())}">{escape(settings.title)}</a></{title_tag}>'
            f'<nav aria-label="全体">{links}<a href="{escape(settings.url("ai.html"))}">AI から使う</a></nav></header>')


def age_words(row):
    """年齢と区切り方を短く。例: 18 歳に満たない・15 歳になった年度の終わりまで"""
    words = {"lessThan": "に満たない", "atLeast": "から", "reached": "になる時", "fiscalYearEndAfterReaching": "になった年度の終わり"}
    return f'{row["age"]} 歳{words.get(row["relation"], "")}'


def row_html(row, where, quote, head=None):
    who = row.get("who") or ""
    who = f'{who}：' if who and not who.endswith("者") or "、" in who or "又は" in who else ""
    stopped = '<span class="stopped">施行停止中</span>' if row["law_id"] in LAW_NOTES else ""
    what = f'<span class="what">{escape(who + row["for"])}</span>' if row.get("for") else ""
    source = f'<a href="{escape(row["source"])}">e-Gov で条文を開く</a>' if row.get("source") else ""
    months = f'（{row["age"]} 歳 {row["months"]} か月）' if row.get("months") else ""
    return (f'<li><details><summary><span class="law">{escape(head or row["law"])}</span> <span class="place">{escape(where)}{months}</span>{stopped}{what}</summary>'
            f'{quote}<p class="go">{source}<a href="{escape(row["uri"])}">このデータの頁</a></p></details></li>')


def in_law_order(rows):
    """法律の古い順・条の順。はじめの 5 件は、同じ法律が重ならないように前へ出す。"""
    def key(r):
        parts = [r.get(k, "0") for k in ("article", "paragraph", "item")]
        return r["law_id"], [[int(n) for n in part.split("_")] if part.replace("_", "").isdigit() else [0] for part in parts], r["no"]

    rows = sorted(rows, key=key)
    first, seen = [], set()
    for r in rows:
        if r["law_id"] not in seen and len(first) < FIRST:
            first.append(r)
            seen.add(r["law_id"])
    chosen = {r["no"] for r in first}
    return first + [r for r in rows if r["no"] not in chosen]


def block(heading, note, rows, draw, level="h2", name=""):
    items = [draw(r) for r in in_law_order(rows)]
    rest = ""
    if len(items) > FIRST + 2:
        rest = (f'<details class="more"><summary>残り {len(items) - FIRST:,} 件を見る</summary><ul class="rows">' + "".join(items[FIRST:]) + "</ul></details>")
        items = items[:FIRST]
    note = f'<p class="note">{escape(note)}</p>' if note else ""
    body = f'<ul class="rows">{"".join(items)}</ul>{rest}' if items else '<p class="none">この決まり方の条文はありません。</p>'
    return f'<section class="block {name}"><{level}>{escape(heading)} <span class="count">{len(rows):,} 件</span></{level}>{note}{body}</section>'


def age_body(settings, age, groups, ages, where, quote, heading="h1"):
    """groups＝比べ方→行の一覧／ages＝[(年齢, 件数)]／where・quote＝行から場所の字と条文の HTML を作る関数"""
    rows = [r for listed in groups.values() for r in listed]
    hero = pick_hero(age, rows)
    numbers = [a for a, _ in ages]
    i = numbers.index(age)
    page = lambda a: escape(settings.url(settings.age_path(a) + ".html"))
    before = f'<a rel="prev" href="{page(numbers[i - 1])}"><span aria-hidden="true">←</span> {numbers[i - 1]}<span class="unit"> 歳</span></a>' if i else "<span></span>"
    after = f'<a rel="next" href="{page(numbers[i + 1])}">{numbers[i + 1]}<span class="unit"> 歳</span> <span aria-hidden="true">→</span></a>' if i + 1 < len(numbers) else "<span></span>"
    chips = "".join(
        f'<li><a href="{page(a)}"{" aria-current=page" if a == age else ""}><b>{a}</b><small>{n:,}<span class="sr"> 件</span></small></a></li>' for a, n in ages)
    draw = lambda r: row_html(r, where(r), quote(r))
    halves = "".join(block(MAIN[k].format(a=age), "", groups.get(k, []), draw, name=k) for k in MAIN)
    others = "".join(block(t.format(a=age), n.format(a=age), groups[k], draw, "h3", "other") for k, (t, n) in OTHERS.items() if groups.get(k))
    others = f'<section class="others"><h2>ほかの区切り方</h2>{others}</section>' if others else ""
    counts = [(f"{age} 歳に満たない人", len(groups.get("lessThan", []))), (f"{age} 歳からの人", len(groups.get("atLeast", [])))]
    counts.append(("ほかの区切り方", len(rows) - sum(n for _, n in counts)))
    split = "　 ".join(f"<span>{label} <b>{n:,}</b> 件</span>" for label, n in counts)
    size = "long" if len(hero["sentence"]) > 46 else "mid" if len(hero["sentence"]) > 24 else "short"
    return f"""<section class="hero {size}">{hero_quote(hero)}
<p class="from">{escape(hero["law"])} {escape(where(hero))}　<a href="{escape(hero["source"])}">e-Gov で条文を開く</a></p></section>
<div class="turn">{before}<{heading} class="age"><b>{age}</b><i>歳</i><span>年齢の条件 {len(rows):,} 件</span></{heading}>{after}</div>
<p class="split">{split}</p>
<p class="how">下の行を押すと、その場で条文が開きます。法律の名前の下の短い説明は AI の要約です。判断には条文を使ってください。</p>
<div id="conditions"><div class="halves">{halves}</div>
{others}</div>
<nav class="pick" aria-labelledby="pick"><h2 id="pick">年齢を選ぶ</h2><p class="note">条文に出てくる {len(ages)} の年齢です。小さい数字は件数です。</p><ul>{chips}</ul></nav>"""


def about(settings, totals):
    s = lambda p: escape(settings.url(settings.snapshot + p))
    top = f'古い年金の額を計算し直すための法律 {totals["pension_laws"]} 本だけで {totals["pension_rows"]:,} 件あります。' if totals.get("pension_laws") else ""
    return f"""<section class="about"><h2>こんな時に</h2>
<ul class="uses">
<li><b>授業で</b>「18 歳で何が変わる？」に、条文そのもので答える。<a href="{escape(settings.url("lesson.html"))}">学習指導要領の文から引く</a></li>
<li><b>記事や資料の確認で</b>「何歳から」と書く前に、もとの条と号を確かめる。</li>
<li><b>道具やAIを作る時に</b>年齢の条件を、法律の番号と条番号のついた形で読みこむ。</li>
</ul>
<h2>このデータについて</h2>
<p>{escape(settings.reference_date)} に効いている法律の本則から、「十八歳に満たない者」のような年齢の条件を 1 か所ずつ取り出しました。法律 {totals["laws"]:,} 本・条件 {totals["conditions"]:,} 件です。規則と言語モデルの 2 つの方法で別々に読み、割れた所は条文を読み直して決めました。</p>
<p>件数は条文の中の場所の数で、決まりの大事さの順ではありません。{escape(top)}</p>
<p>入っていない物: 附則・別表・政令・省令と、「成年」「出生の日から三年」のように年齢の数字を書かない所。年齢の数え方（誕生日の前日に達するかなど）の法的な当てはめもしていません。</p>
<p>法律は変わります。法律ごとの頁にある「いまの e-Gov の版と照らす」を押すと、この日の版のままか、これから効く改正があるかが分かります。</p>
<p><a href="{s("data/index.html")}">データを受け取る</a>　<a href="{s("data/decisions.csv")}">読み直して決めた所の一覧（CSV）</a></p></section>"""


def ai_body(settings):
    u = lambda p: escape(settings.url(p))
    one = settings.url(settings.age_path(18) + ".json")
    return f"""<p class="lead">ChatGPT や Claude などの AI に、下の文をそのまま貼って使います。Web の頁を読める AI で使います。答えは、付いてきたリンクから条文で確かめてください。</p>
<pre class="ask">{u("llms.txt")} を読んで、18 歳になると法律で変わることを 5 つ、条番号と条文のリンクつきで教えて。</pre>
<p>試したのは Claude Sonnet で 1 回だけで、llms.txt からデータまで辿り、5 つとも条番号と条文のリンクを付けて答えました（2027-01-01）。ほかの AI では試していません。</p>
<h2>プログラムから使う</h2>
<dl><dt>年齢で引く</dt><dd><a href="{escape(one)}">{escape(one)}</a><br>18 を別の年齢に替えると、その年齢の条件が JSON で返ります。登録も API キーも要りません。</dd>
<dt>軽い一覧</dt><dd><a href="{escape(one[:-5] + ".txt")}">{escape(one[:-5] + ".txt")}</a><br>同じ条件を 1 件 1 行の文字で並べた物です。AI に読ませる時はこちらが軽く済みます。</dd>
<dt>AI 向けの案内</dt><dd><a href="{u("llms.txt")}">llms.txt</a>（何のデータか、頁の URL の決まり、入っていない物を書いた短い文書です）</dd>
<dt>つながるデータ</dt><dd>法律ごとに JSON-LD と Turtle があります。条件 1 件ごとに、変わらない URI が付いています。</dd>
<dt>言葉の意味</dt><dd><a href="{u("ns.html")}">語彙と比べ方の説明</a></dd></dl>"""
