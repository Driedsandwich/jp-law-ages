# 何歳何条

いまの日本の法律に書かれた年齢の条件を、1 か所ずつ取り出したオープンデータです。「18 歳で何が変わるか」を、条文の一文と条番号つきで引けます。

![「年齢十八歳をもって、成年とする」の一文の下で、18 歳に満たない人と 18 歳からの人の条文が左右に並ぶ画面](screen.png)

- 画面: https://driedsandwich.github.io/jp-law-ages/
- AI とプログラム向けの案内: https://driedsandwich.github.io/jp-law-ages/llms.txt
- 18 歳の条件（JSON）: https://driedsandwich.github.io/jp-law-ages/2027-01-01/age/18.json

2027-01-01 に効いている法律の本則から、190 本の法律の 2,370 件を載せています。年齢は 46 種類です。形は CSV、JSON、JSON-LD、Turtle の 4 つで、どれも同じ中身です。条件 1 件ごとに URI があり、e-Gov 法令検索の、その日の版の条文へ戻れます。

## 使う前に知っておくこと

- 入っていない物: 附則、別表、政令、省令。「成年」や「出生の日から三年」のように、年齢の数字を書かない条文。
- 2,370 件のうち 784 件は、古い年金の額を計算し直すための 5 本の法律にあります。件数は、決まりの大事さを表しません。
- 「誰の」と「何が決まる」の短い説明は、言語モデルが書いた要約です。判断には条文を使ってください。
- 取り出しは、規則と言語モデルの 2 つの方法で別々に行い、割れた所などの 133 か所は条文を読み直して決めました。2 つの読みが一致した条件 2,303 件から 100 件を無作為に選んで条文と照らすと、比べ方（満たない・以上など）は 100 件とも合いました。ただし「三歳以上児童手当」のように法律が付けた名前の一部が 2 件混ざっていたので、同じ形の 21 件を全部探して条件から外しました。選んだ 100 行は sample.csv にあります。照らしたのも AI で、法律の専門家の確かめは受けていません。
- e-Gov の「現行」をそのまま使っています。施行が停止されている 2 本（陪審法と、財政構造改革の推進に関する特別措置法）には印を付けました。

## 版が古くなった時

法律ごとの頁の「いまの e-Gov の版と照らす」は、押した時に e-Gov の法令 API へ 1 回聞き、この日の版のままか、これから効く改正があるかを出します。新しい日付の版は、次の順で作ります。前の版の頁と URI は消えずに残り、新しい基準日の URI で並んで出ます。

1. e-Gov 法令検索の「XML 一括ダウンロード」から、全法令の zip を取ります。
2. `python3 -I extract/extract.py <zip> <基準日 YYYYMMDD> extracted.jsonl` で、年齢の書かれた一文を規則で取り出します。
3. `python3 -I extract/carry_over.py <zip> <基準日> extracted.jsonl input/rows.jsonl new.jsonl todo.jsonl` で、一文が 1 字も変わらない行に、前の版で読んだ結果を引き継ぎます。
4. todo.jsonl に出た行だけ条文を読み、new.jsonl の誰の（who）・何が決まる（for）・比べ方（relation）を埋めます。
5. new.jsonl を input/rows.jsonl に置き、config.json の基準日を替えて build.py を実行します。

2027-01-01 の版をこの順で作り直すと、公開中の 2,771 行と同じ物が出ます。2027-04-01 の版では、2,765 行のうち 2,712 行を引き継ぎ、読み直すのは 53 行でした（どちらも 2027-01-01 に試した値）。この比べから作ったのが「2027 年 4 月 1 日に変わる年齢」の頁で、データは input/changes/ にあります。

## 出典と利用の条件

出典: e-Gov 法令検索（https://laws.e-gov.go.jp/ ）の法令データ、公共データ利用規約（第 1.0 版）。条文から年齢の条件を取り出して加工しました。データは CC BY 4.0、プログラムは MIT です。作者は新宅えらです。データを使う時は「何歳何条」（新宅えら、CC BY 4.0）のように書いてください。

法律ごとの外のデータへのつながり（input/law_links.json）は、Wikidata（CC0）と、国立国会図書館の Web NDL Authorities から取得した典拠データ、日本法令索引の番号（Wikidata にある値）、DBpedia Japanese、学習指導要領LOD（CC BY 4.0）です。190 本のうち、Wikidata が 152 本、日本法令索引が 150 本、DBpedia Japanese が 143 本、典拠が 74 本つながっています。学習指導要領LODとは、いまの学習指導要領の文に授業の中身として名前が出てくる 5 本（労働基準法など）だけをつなぎました。Wikidata とは e-Gov の法令 ID の一致で、典拠とは法律の題の一致でつなぎ、典拠の注記が前の法律だと言う 3 本は今の法律の典拠に替えました。

SPARQL を試す頁は、同梱した Oxigraph 0.5.14（vendor/oxigraph、MIT）で動きます。

## 作り直し方

Python 3.11 以上で、このフォルダから実行します。公開先は dist/ の中身です。題・土台の URL・基準日は config.json にあります。

    python3 build.py
    python3 -m pip install -r requirements-dev.txt
    python3 -m unittest -v

## 欄

| 欄 | 内容 |
| --- | --- |
| no、law_id、law、law_num、in_force_since | 入力行の番号、法令 ID、法律名、法律番号、この版の施行日（年月日 8 桁） |
| article、paragraph、item、subitem1、subitem2、in_table | 条・項・号・号の下の二階層と、本則中の表の印。31_23 は第三十一条の二十三 |
| age、months、age_text、full_age、relation | 年・月・原文の年齢表記・「満」の有無・比べ方。比べ方は用語集（dist/ns.html）を参照 |
| sentence、start、end、exception_in_sentence | 条文の一文、年齢の字の開始・終了位置、同じ文にある例外の印。位置は Unicode の符号位置で 0 から数え、終了位置の字は含まない |
| role、checked、note | 行の役割、照合結果、読み直したときの理由 |
| who、for、read_with_parent | 誰の・何が決まるについての AI 要約と、上位の条文も読んだ要約欄 |
| source、anchor、elm、revision、api_url | 版を固定した出典頁、そのアンカー、API の要素名、版番号、それらを使った API URL |
| place_order、fragment、uri、duration | 場所内の順、頁内で使う ID、条件の URI、年と月から作った期間の表記 |

## 数え方

入力の 1 行を 1 か所とし、role が condition の行だけを条件に数えます。年齢別の集計は年でまとめ、月のある行もその年の頁に載せます。decisions.csv は checked が decided の全行で、条件に数えなかった行も含みます。sample.csv は無作為に選んだ 100 行で、relation_fits_text は比べ方が条文と合ったか、is_condition は照らした後も条件に数えるかです。

場所内の順は同じ法律・条・項・号・号の下の階層で、役割を問わず入力順に 1 から振ります。場所の値が ASCII の英数字とアンダースコアだけならそのまま使い、それ以外は ~ に続けて UTF-8 バイトを小文字の十六進で並べます。
