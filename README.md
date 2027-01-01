# 作り直し方

Python 3.11 以上で、このフォルダから実行します。公開先は dist/ の中身です。題・土台の URL・基準日は config.json にあります。

    python3 build.py
    python3 -m pip install -r requirements-dev.txt
    python3 -m unittest -v

# 欄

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

# 数え方

入力の 1 行を 1 か所とし、role が condition の行だけを条件に数えます。年齢別の集計は年でまとめ、月のある行もその年の頁に載せます。decisions.csv は checked が decided の全行で、条件に数えなかった行も含みます。

場所内の順は同じ法律・条・項・号・号の下の階層で、役割を問わず入力順に 1 から振ります。場所の値が ASCII の英数字とアンダースコアだけならそのまま使い、それ以外は ~ に続けて UTF-8 バイトを小文字の十六進で並べます。
