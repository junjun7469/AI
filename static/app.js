"use strict";
const $ = (id) => document.getElementById(id);
let built = false;
let fails = 0;

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;   // 常に textContent(AI出力を安全に表示)
  return e;
}
const AI_LABEL = {
  no_key: "キー未設定→定型文",
  failed: "接続できず→定型文 / offline → template",
};
const fmt = (v, m) => Number(v).toFixed(m.decimals);

function build(s) {
  const co = s.company || {};
  $("company").textContent = `${co.name_ja || ""} / ${co.name_en || ""}`;
  $("mission").textContent = `${co.mission_ja || ""}`;
  $("vtitle").textContent = `${co.vision_title_ja || ""} / ${co.vision_title_en || ""}`;
  $("vja").textContent = co.vision_ja || ""; $("ven").textContent = co.vision_en || "";
  $("facility").textContent = `${s.facility_ja} / ${s.facility_en}`;
  const cards = $("cards"), charts = $("charts"), btns = $("buttons");
  for (const [k, m] of Object.entries(s.metrics)) {
    const c = el("div", "card"); c.id = "card-" + k;
    c.append(el("div", "name", `${m.label_ja} / ${m.label_en}`));
    const v = el("div", "val"); v.id = "val-" + k; c.append(v);
    c.append(el("div", "range", `正常範囲(デモ設定) ${m.normal_min}–${m.normal_max} ${m.unit}`));
    cards.append(c);

    const b = el("div", "chartbox");
    const t = el("div", "t", `${m.label_ja} / ${m.label_en}`);
    t.append(el("span", "", `${m.unit} · 直近約${Math.round(s.points.length * s.interval_sec / 60)}分(模擬)`));
    b.append(t);
    const cv = document.createElement("canvas"); cv.id = "cv-" + k; b.append(cv);
    charts.append(b);
  }
  for (const [name, sc] of Object.entries(s.scenarios)) {
    const b = el("button", "", sc.label_ja);
    b.append(el("small", "", sc.label_en));
    b.dataset.name = name;
    b.onclick = () => post("/api/scenario", { name });
    btns.append(b);
  }
  const r = el("button", "reset", "正常に戻す");
  r.append(el("small", "", "Reset to normal"));
  r.onclick = () => post("/api/reset", {});
  btns.append(r);
  built = true;
}

async function post(url, body) {
  await fetch(url, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
  refresh();
}

function drawChart(k, m, pts) {
  const cv = $("cv-" + k);
  const dpr = window.devicePixelRatio || 1;
  const W = cv.clientWidth, H = cv.clientHeight;
  cv.width = W * dpr; cv.height = H * dpr;
  const g = cv.getContext("2d");
  g.scale(dpr, dpr);
  const L = 44, R = 8, T = 6, B = 18;
  const x = (i) => L + (i / Math.max(1, pts.length - 1)) * (W - L - R);
  const y = (v) => T + (1 - (v - m.chart_min) / (m.chart_max - m.chart_min)) * (H - T - B);
  g.font = "11px sans-serif"; g.textBaseline = "middle";
  // 正常範囲の帯
  g.fillStyle = "#e4f1ef";
  g.fillRect(L, y(m.normal_max), W - L - R, y(m.normal_min) - y(m.normal_max));
  g.strokeStyle = "#7fb5b0"; g.setLineDash([4, 3]);
  for (const v of [m.normal_min, m.normal_max]) { g.beginPath(); g.moveTo(L, y(v)); g.lineTo(W - R, y(v)); g.stroke(); }
  g.setLineDash([]);
  // 軸ラベル
  g.fillStyle = "#5d6b73"; g.textAlign = "right";
  for (const v of [m.chart_min, m.normal_min, m.normal_max, m.chart_max]) g.fillText(String(v), L - 5, y(v));
  g.textAlign = "left"; g.textBaseline = "alphabetic";
  g.fillText("過去", L, H - 3); g.textAlign = "right"; g.fillText("現在", W - R, H - 3);
  // 折れ線
  g.lineWidth = 2; g.strokeStyle = "#2a6f6b"; g.beginPath();
  pts.forEach((p, i) => { const yy = y(Math.min(m.chart_max, Math.max(m.chart_min, p[k]))); i ? g.lineTo(x(i), yy) : g.moveTo(x(i), yy); });
  g.stroke();
  // 範囲外の点は赤(色+大きさで区別)
  g.fillStyle = "#b3261e";
  pts.forEach((p, i) => {
    if (p[k] < m.normal_min || p[k] > m.normal_max) {
      g.beginPath(); g.arc(x(i), y(Math.min(m.chart_max, Math.max(m.chart_min, p[k]))), 3, 0, 7); g.fill();
    }
  });
}

function renderAlerts(s) {
  const box = $("alertlist");
  box.replaceChildren();
  if (!s.alerts.length) { box.append(el("p", "empty", "現在、アラートはありません。/ No alerts yet.")); return; }
  for (const a of s.alerts) {
    const m = s.metrics[a.metric];
    const d = el("div", "alert" + (a.resolved ? " resolved" : ""));
    const h = el("div", "head");
    h.append(el("b", "", `${m.label_ja} / ${m.label_en}`));
    const low = a.direction === "low";
    const peakLabel = low ? "最小 / min" : "最大 / max";
    h.append(el("span", "",
      `検知 / detected ${a.time} · ${fmt(a.value, m)} ${m.unit} → ` +
      `${peakLabel} ${a.peak_time || a.time} · ${fmt(a.peak ?? a.value, m)} ${m.unit}`));
    h.append(el("span", "dir", low ? "▼ 低 / below range" : "▲ 高 / above range"));
    h.append(el("span", "chip", a.resolved ? `復帰 / Recovered ${a.resolved_time || ""}` : "異常 / ABNORMAL"));
    d.append(h);
    const cols = el("div", "cols");
    const j = el("div"), e = el("div");
    j.append(el("h4", "", "日本語"), el("p", "", a.status === "generating" ? "説明文を生成中…" : a.ja));
    e.append(el("h4", "", "ENGLISH (plain)"), el("p", "", a.status === "generating" ? "Generating explanation…" : a.en));
    cols.append(j, e); d.append(cols);
    let src = "";
    if (a.status === "done") {
      src = a.source === "ai"
        ? `Claude (${s.model}) が生成 / Generated by Claude · 模擬データに基づく例示 / based on simulated data`
        : "定型文(AI未使用) / Template text (AI not used)";
    }
    d.append(el("div", "src", src));
    box.append(d);
  }
}

function render(s) {
  if (!built) build(s);
  for (const [k, m] of Object.entries(s.metrics)) {
    const st = s.status[k];
    const c = $("card-" + k);
    c.classList.toggle("bad", st.abnormal);
    const v = $("val-" + k);
    v.replaceChildren(document.createTextNode(fmt(st.value, m)), el("small", "", m.unit),
      el("span", "chip", st.abnormal ? "異常 / ABNORMAL" : "正常 / Normal"));
    drawChart(k, m, s.points);
  }
  document.querySelectorAll("#buttons button[data-name]").forEach((b) =>
    b.classList.toggle("active", s.active_scenarios.includes(b.dataset.name)));
  renderAlerts(s);
  $("livetext").textContent = `模擬データ更新中 / live (simulated) · AI: ${AI_LABEL[s.ai_state] || "Claude"}`;
  $("live").querySelector(".dot").classList.add("on");
}

async function refresh() {
  try {
    const r = await fetch("/api/state");
    render(await r.json());
    fails = 0;
  } catch (e) {
    if (++fails > 1) {
      $("livetext").textContent = "サーバーに接続できません / disconnected";
      $("live").querySelector(".dot").classList.remove("on");
    }
  }
}
refresh();
setInterval(refresh, 2000);
window.addEventListener("resize", refresh);
