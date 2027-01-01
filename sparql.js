// この頁の中だけで SPARQL を動かす。データと部品（Oxigraph 0.5.14・MIT）は、最初に実行した時に読み込む。
const box = document.querySelector("#sparql");
const query = box.querySelector("textarea");
const state = box.querySelector("[role=status]");
const out = box.querySelector("#result");
const run = box.querySelector("#run");
const save = box.querySelector("#save");
const SHOW = 500;
let store, oxigraph, csv = "";

async function prepare() {
  if (store) return;
  state.textContent = "データを読み込んでいます。最初の 1 回だけ、数秒かかります。";
  oxigraph = await import("./vendor/oxigraph/web.js");
  const [reply] = await Promise.all([fetch(box.dataset.source), oxigraph.default()]);
  if (!reply.ok) throw new Error("データを読み込めませんでした（" + reply.status + "）。");
  const loaded = new oxigraph.Store();
  loaded.load(await reply.text(), { format: "text/turtle", base_iri: reply.url });
  store = loaded;
}

function cell(term) {
  const td = document.createElement("td");
  if (!term) return td;
  if (term.termType === "NamedNode" && /^https?:/.test(term.value)) {
    const a = document.createElement("a");
    a.href = term.value;
    let label = term.value;
    try { label = decodeURI(term.value); } catch { /* 読めない綴りはそのまま見せる */ }
    a.textContent = label.replace(/^https?:\/\//, "");
    td.append(a);
  } else td.textContent = term.value;
  return td;
}

const quote = (text) => '"' + String(text).replace(/"/g, '""') + '"';

function table(rows) {
  const names = [...new Set(rows.flatMap((row) => [...row.keys()]))];
  const el = document.createElement("table");
  const head = el.createTHead().insertRow();
  for (const name of names) {
    const th = document.createElement("th");
    th.scope = "col";
    th.textContent = name;
    head.append(th);
  }
  const body = el.createTBody();
  for (const row of rows.slice(0, SHOW)) body.insertRow().append(...names.map((name) => cell(row.get(name))));
  csv = [names, ...rows.map((row) => names.map((name) => row.get(name)?.value ?? ""))]
    .map((line) => line.map(quote).join(",")).join("\r\n");
  return el;
}

run.addEventListener("click", async () => {
  run.disabled = true;
  save.hidden = true;
  out.replaceChildren();
  try {
    await prepare();
    const start = performance.now();
    const found = store.query(query.value);
    const took = Math.round(performance.now() - start);
    if (typeof found === "boolean") state.textContent = found ? "答えは「はい」（true）です。" : "答えは「いいえ」（false）です。";
    else if (typeof found === "string") { state.textContent = took + " ミリ秒"; out.textContent = found; }
    else if (found.length && !(found[0] instanceof Map)) {
      state.textContent = found.length.toLocaleString() + " 組（" + took + " ミリ秒）";
      const pre = document.createElement("pre");
      pre.textContent = found.slice(0, SHOW).map(String).join("\n");
      out.append(pre);
    } else {
      state.textContent = found.length.toLocaleString() + " 件（" + took + " ミリ秒）"
        + (found.length > SHOW ? "。頁には最初の " + SHOW + " 件を出しています。CSV には全部入ります。" : "");
      if (found.length) { out.append(table(found)); save.hidden = false; }
    }
  } catch (error) {
    state.textContent = "実行できませんでした。" + (error?.message ?? error);
  }
  run.disabled = false;
});

save.addEventListener("click", () => {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob(["\ufeff" + csv], { type: "text/csv" }));
  a.download = "result.csv";
  a.click();
  URL.revokeObjectURL(a.href);
});

for (const button of box.querySelectorAll("[data-query]"))
  button.addEventListener("click", () => { query.value = button.dataset.query; run.click(); });
