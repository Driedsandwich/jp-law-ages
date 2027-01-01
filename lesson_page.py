"""学習指導要領の文から、そこに名前が出る法律の年齢の条件へ進む頁。つながりは input/law_links.json の course_of_study（学習指導要領LOD の URI）。"""
from html import escape

TITLE = "学習指導要領の文から年齢の条文へ"
# 学習指導要領LOD の school・subjectArea・subject を読んで書いた所在。無い URI は所在を出さない。
WHERE = {
    "8323233211400000": "中学校 社会（公民的分野）3 年",
    "84T6505240000000": "高等学校 水産（漁業）",
    "8De1505240000000": "特別支援学校高等部 保健理療（医療と社会）",
    "8Df1505240000000": "特別支援学校高等部 理療（医療と社会）",
    "8Ej1503131000000": "特別支援学校高等部 クリーニング（クリーニング関係法規）",
}


def lessons(laws):
    """[(文, [URI], [法律])]。同じ文が別の科目にもある時は 1 つにまとめる。"""
    found = {}
    for law in laws:
        for item in law["links"].get("course_of_study", ()):
            uris, listed = found.setdefault(item["text"], ([], []))
            if item["uri"] not in uris:
                uris.append(item["uri"])
            if law not in listed:
                listed.append(law)
    return sorted(((text, *pair) for text, pair in found.items()), key=lambda item: item[1][0])


def content(laws, rows_of, block, query):
    parts = ['<p class="lead">学習指導要領の文に名前が出てくる法律について、年齢の条件を条文で並べました。'
             '文は学習指導要領LOD、条文は e-Gov のデータで、法律の URI がつなぎ目です。</p>']
    for text, uris, listed in lessons(laws):
        places = "".join(f'<a href="{escape(uri)}">{escape(WHERE.get(uri.rsplit("/", 1)[-1], uri))}</a>' for uri in uris)
        parts.append(f'<section class="lesson"><h2>{"・".join(escape(law["law"]) for law in listed)}</h2>'
                     f'<blockquote><p>{escape(text)}</p></blockquote><p class="go">{places}</p>'
                     + "".join(block(law["law"], rows_of[law["law_id"]]) for law in listed) + "</section>")
    parts.append('<section><h2>同じ事を自分で問い合わせる</h2><p>このつながりはデータに入っています。'
                 f'<a href="{escape(query)}">SPARQL を試す頁</a>の「学習指導要領の文の URI から年齢の条件へ」で、URI を替えて引けます。</p>'
                 '<p>つないだのは、いまの学習指導要領の文に、授業の中身として法律の名前が出てくる所だけです。'
                 '学習指導要領LOD（https://w3id.org/jp-cos/ ）は CC BY 4.0 で、文をそのまま載せています。</p></section>')
    return "\n".join(parts)
