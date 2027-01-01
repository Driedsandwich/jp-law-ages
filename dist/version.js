// この頁の版と、e-Gov 法令検索のいまの版を照らす。押した時だけ、e-Gov の法令 API に 1 回聞く。
const box = document.querySelector("#version");
const button = box.querySelector("button");
const out = box.querySelector("[role=status]");
const day = (text) => text ? text.replace(/^(\d+)-0?(\d+)-0?(\d+)$/, "$1 年 $2 月 $3 日") : "日が決まっていない";

button.addEventListener("click", async () => {
  button.disabled = true;
  out.textContent = "e-Gov に聞いています。";
  try {
    const reply = await fetch("https://laws.e-gov.go.jp/api/2/law_revisions/" + box.dataset.law, { headers: { Accept: "application/json" } });
    if (!reply.ok) throw new Error(reply.status);
    const { revisions } = await reply.json();
    const now = revisions.find((r) => r.current_revision_status === "CurrentEnforced");
    const next = revisions.filter((r) => r.current_revision_status === "UnEnforced")
      .map((r) => [r.amendment_enforcement_date || r.amendment_scheduled_enforcement_date, r.amendment_law_title])
      .sort((a, b) => (a[0] || "9").localeCompare(b[0] || "9"));
    const lines = [!now ? "いま効いている版が見つかりませんでした。e-Gov で確かめてください。"
      : now.law_revision_id === box.dataset.revision ? "いまの版と同じです。"
      : "この頁の後に版が変わりました。いまの版は、" + day(now.amendment_enforcement_date) + "に効き始めた物です。e-Gov で条文を確かめてください。"];
    if (next.length) lines.push("これから効く改正が " + next.length + " つあります。次は " + day(next[0][0]) + "の「" + next[0][1] + "」です。年齢の条件が変わるとは限りません。");
    out.replaceChildren(...lines.map((line) => Object.assign(document.createElement("span"), { textContent: line })));
  } catch {
    out.textContent = "e-Gov から答えを受け取れませんでした。少し待って、もう一度押してください。";
  }
  button.disabled = false;
});
