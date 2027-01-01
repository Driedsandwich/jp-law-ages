"""SPARQL を試す頁の中身。動かすのは読む人のブラウザーで、送り先のサーバーは無い。"""
from html import escape
from pathlib import Path

HERE = Path(__file__).parent
ASSETS = ("sparql.js", "vendor/oxigraph/web.js", "vendor/oxigraph/web_bg.wasm", "vendor/oxigraph/LICENSE-MIT.txt")


def content(source, size, examples, download):
    """source＝この頁から見た Turtle の場所、examples＝[(説明, 問い合わせ)]、download＝同じデータの取り方の HTML"""
    buttons = "\n".join(
        f'<li><button type="button" data-query="{escape(query)}">{escape(label)}</button></li>' for label, query in examples
    )
    return f"""<p class="lead">このデータに、SPARQL（つながったデータに問い合わせる言葉）で質問できます。例を押すと、そのまま動きます。</p>
<div id="sparql" data-source="{escape(source)}">
<ul class="examples">
{buttons}
</ul>
<label for="query">問い合わせ（書き換えて使えます）</label>
<textarea id="query" rows="14" spellcheck="false">{escape(examples[0][1])}</textarea>
<p class="act"><button type="button" id="run">実行する</button> <button type="button" id="save" hidden>結果を CSV で受け取る</button> <span role="status"></span></p>
<div id="result" tabindex="0" role="region" aria-label="結果"></div>
<noscript><p>この頁は JavaScript を使います。</p></noscript>
</div>
<p>問い合わせは、あなたのブラウザーの中だけで動きます。最初の 1 回に{escape(size)}を読み込みます。ほかのサイトのデータへまたがる問い合わせ（SERVICE）はできません。{download}</p>
<p>動かしている部品は <a href="https://github.com/oxigraph/oxigraph">Oxigraph</a> 0.5.14（<a href="vendor/oxigraph/LICENSE-MIT.txt">MIT</a>）です。</p>
<script type="module" src="sparql.js"></script>"""


def assets(root):
    for name in ASSETS:
        target = Path(root) / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((HERE / name).read_bytes())
