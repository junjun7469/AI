#!/usr/bin/env python3
"""AI湯守 デモ用サーバー(標準ライブラリのみ・追加インストール不要)

- 模擬データを生成して配信する(実データではない)
- 正常範囲を外れたら Claude API で日本語/平易な英語の説明文を生成する
- API が使えないときは定型文に切り替える(画面に明示)
"""
import json
import os
import random
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parent
STATIC = BASE / "static"
CFG = json.loads((BASE / "config.json").read_text(encoding="utf-8"))
METRICS = CFG["metrics"]
SCENARIOS = CFG["scenarios"]


def load_dotenv():
    """同じフォルダの .env に ANTHROPIC_API_KEY=... があれば読み込む(任意)。"""
    p = BASE / ".env"
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_dotenv()

LOCK = threading.Lock()
STATE = {
    "values": {k: m["baseline"] for k, m in METRICS.items()},
    "targets": {},          # metric -> 目標値(異常シナリオ実行中)
    "active_scenarios": [],
    "points": [],           # [{t, temp, ph, flow}]
    "alerts": [],           # 新しい順
    "out_count": {k: 0 for k in METRICS},
    "active_alert": {},     # metric -> alert id
    "last_ai_call": {},     # metric -> epoch
    "next_id": 1,
    "ai_state": "unknown",  # unknown / ok / failed(直近の API 呼び出し結果)
}

AI_TIMEOUT_SEC = 10  # これを超えたら待たずに定型文へ切り替える(会場Wi-Fiが不安定な場合の対策)


def now_str():
    return datetime.now().strftime("%H:%M:%S")


# ---------------- 定型文(AI未使用時) ----------------
def fallback_text(metric, direction, value, unit):
    m = METRICS[metric]
    v = f"{value:.{m['decimals']}f}{unit}"
    rng = f"{m['normal_min']}–{m['normal_max']}{unit}"
    if direction == "low":
        ja = (f"{m['label_ja']}が {v} となり、設定した正常範囲({rng})を下回りました。"
              f"模擬データに基づく例示です。実際の運用では、現場での確認が必要です。")
        en = (f"{m['label_en']} fell to {v}, below the configured normal range ({rng}). "
              f"For an inn, a value outside range can affect guest comfort and bath operations, "
              f"so staff would want to check it. (Simulated data; template text.)")
    else:
        ja = (f"{m['label_ja']}が {v} となり、設定した正常範囲({rng})を上回りました。"
              f"模擬データに基づく例示です。実際の運用では、現場での確認が必要です。")
        en = (f"{m['label_en']} rose to {v}, above the configured normal range ({rng}). "
              f"For an inn, a value outside range can affect guest comfort and bath operations, "
              f"so staff would want to check it. (Simulated data; template text.)")
    return ja, en


# ---------------- Claude API ----------------
SYSTEM_PROMPT = """You write short explanatory notes for a DEMO dashboard of "AI Yumori" (AI湯守), \
a concept for monitoring hot-spring (onsen) water at Japanese ryokan inns. ALL data is SIMULATED.

Rules:
- Use ONLY the numbers given in the user message. Do not invent other measurements.
- Do NOT state a definite cause. If you mention possibilities, say they are things to check.
- Do NOT claim any accuracy, track record, savings, customers, or results.
- Mention briefly that this is simulated demo data.
- Japanese note: 2-3 sentences, polite plain Japanese, for an inn manager.
- English note: 2-3 sentences, plain English (no jargon, no onsen knowledge assumed). The reader is a \
startup-program judge or mentor who knows nothing about hot springs. It must cover (1) what happened, \
and (2) why it matters for running a ryokan (e.g. guest comfort and safety, bath availability, \
staff workload, a spring being a core asset of the inn).
- Output ONLY a JSON object: {"ja": "...", "en": "..."} with no extra text."""


def call_claude(metric, direction, value):
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY not set")
    m = METRICS[metric]
    user = (
        f"Metric: {m['label_en']} ({m['label_ja']})\n"
        f"Current simulated value: {value:.{m['decimals']}f} {m['unit']}\n"
        f"Configured normal range (demo threshold): {m['normal_min']} to {m['normal_max']} {m['unit']}\n"
        f"Direction: {'below' if direction == 'low' else 'above'} the normal range\n"
        f"Facility (use the Japanese name in the Japanese note, the English name in the English note): {CFG['facility_name_ja']} / {CFG['facility_name_en']}"
    )
    body = json.dumps({
        "model": CFG["model"],
        "max_tokens": 700,
        "system": SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": user}],
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages", data=body, method="POST",
        headers={"content-type": "application/json", "x-api-key": key,
                 "anthropic-version": "2023-06-01"})
    with urllib.request.urlopen(req, timeout=AI_TIMEOUT_SEC) as r:
        data = json.loads(r.read().decode("utf-8"))
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    s, e = text.find("{"), text.rfind("}")
    obj = json.loads(text[s:e + 1])
    ja, en = str(obj["ja"]).strip(), str(obj["en"]).strip()
    if not ja or not en:
        raise ValueError("empty text")
    return ja, en


def generate_for_alert(alert_id, metric, direction, value, use_ai):
    source, err = "fallback", None
    ja = en = None
    if use_ai and os.environ.get("ANTHROPIC_API_KEY"):
        # 通信が遅いと urlopen の timeout を何度も待つことがあるため、全体の待ち時間も制限する
        result = {}

        def worker():
            try:
                result["text"] = call_claude(metric, direction, value)
            except Exception as ex:  # noqa: BLE001 - デモを止めないため全て捕捉
                result["error"] = f"{type(ex).__name__}: {ex}"

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        t.join(AI_TIMEOUT_SEC + 2)
        if "text" in result:
            ja, en = result["text"]
            source = "ai"
        else:
            err = result.get("error", "timeout")
            print(f"[warn] Claude API 失敗 → 定型文に切替 ({err})", flush=True)
        with LOCK:
            STATE["ai_state"] = "ok" if source == "ai" else "failed"
    if ja is None:
        ja, en = fallback_text(metric, direction, value, METRICS[metric]["unit"])
    with LOCK:
        for a in STATE["alerts"]:
            if a["id"] == alert_id:
                a.update(status="done", ja=ja, en=en, source=source, error=err)
                break


# ---------------- シミュレーション ----------------
def tick():
    with LOCK:
        pt = {"t": time.time()}
        for k, m in METRICS.items():
            cur = STATE["values"][k]
            target = STATE["targets"].get(k, m["baseline"])
            cur += (target - cur) * 0.22 + random.gauss(0, m["noise"])
            STATE["values"][k] = cur
            pt[k] = round(cur, 3)
            lo, hi = m["normal_min"], m["normal_max"]
            out = cur < lo or cur > hi
            STATE["out_count"][k] = STATE["out_count"][k] + 1 if out else 0
            aid = STATE["active_alert"].get(k)
            if out and STATE["out_count"][k] >= 2 and aid is None:
                direction = "low" if cur < lo else "high"
                aid = STATE["next_id"]
                STATE["next_id"] += 1
                STATE["active_alert"][k] = aid
                last = STATE["last_ai_call"].get(k, 0)
                use_ai = time.time() - last >= CFG["alert_ai_cooldown_sec"]
                if use_ai:
                    STATE["last_ai_call"][k] = time.time()
                STATE["alerts"].insert(0, {
                    "id": aid, "metric": k, "direction": direction, "time": now_str(),
                    "value": round(cur, 3), "peak": round(cur, 3), "peak_time": now_str(),  # value=検知時, peak=復帰までの最小/最大
                    "status": "generating", "resolved": False,
                    "ja": None, "en": None, "source": None, "error": None})
                del STATE["alerts"][20:]
                threading.Thread(target=generate_for_alert,
                                 args=(aid, k, direction, cur, use_ai), daemon=True).start()
            elif out and aid is not None:
                # 異常継続中: 最も悪化した値(低下なら最小、上昇なら最大)を更新
                for a in STATE["alerts"]:
                    if a["id"] == aid:
                        worse = cur < a["peak"] if a["direction"] == "low" else cur > a["peak"]
                        if worse:
                            a["peak"] = round(cur, 3)
                            a["peak_time"] = now_str()
                        break
            elif not out and aid is not None and STATE["out_count"][k] == 0:
                # 正常範囲に復帰
                for a in STATE["alerts"]:
                    if a["id"] == aid:
                        a["resolved"] = True
                        a["resolved_time"] = now_str()
                del STATE["active_alert"][k]
        STATE["points"].append(pt)
        del STATE["points"][:-CFG["history_points"]]


def sim_loop():
    while True:
        tick()
        time.sleep(CFG["interval_sec"])


def snapshot():
    with LOCK:
        status = {}
        for k, m in METRICS.items():
            v = STATE["values"][k]
            status[k] = {"value": round(v, 3),
                         "abnormal": v < m["normal_min"] or v > m["normal_max"]}
        return {
            "facility_ja": CFG["facility_name_ja"], "facility_en": CFG["facility_name_en"],
            "company": CFG.get("company", {}), "model": CFG["model"], "interval_sec": CFG["interval_sec"],
            "ai_available": bool(os.environ.get("ANTHROPIC_API_KEY")),
            "ai_state": STATE["ai_state"] if os.environ.get("ANTHROPIC_API_KEY") else "no_key",
            "metrics": METRICS, "scenarios": SCENARIOS,
            "active_scenarios": list(STATE["active_scenarios"]),
            "status": status, "points": list(STATE["points"]),
            "alerts": [dict(a) for a in STATE["alerts"]],
        }


def apply_scenario(name):
    sc = SCENARIOS.get(name)
    if not sc:
        return False
    with LOCK:
        STATE["targets"][sc["metric"]] = sc["target"]
        # 同じ項目の別シナリオは置き換える
        STATE["active_scenarios"] = [
            n for n in STATE["active_scenarios"] if SCENARIOS[n]["metric"] != sc["metric"]]
        STATE["active_scenarios"].append(name)
    return True


def reset_all():
    with LOCK:
        STATE["targets"].clear()
        STATE["active_scenarios"].clear()


# ---------------- HTTP ----------------
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # ログを静かに
        pass

    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/state":
            return self._json(snapshot())
        if path == "/":
            path = "/index.html"
        f = (STATIC / path.lstrip("/")).resolve()
        if STATIC.resolve() not in f.parents or not f.is_file():
            return self._send(404, b"not found", "text/plain")
        self._send(200, f.read_bytes(), MIME.get(f.suffix, "application/octet-stream"))

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            data = json.loads(raw or b"{}")
        except ValueError:
            return self._json({"ok": False}, 400)
        if self.path == "/api/scenario":
            return self._json({"ok": apply_scenario(str(data.get("name")))})
        if self.path == "/api/reset":
            reset_all()
            return self._json({"ok": True})
        self._json({"ok": False}, 404)


def main():
    for _ in range(60):  # 起動直後からグラフに少し履歴がある状態にする
        tick()
    n = len(STATE["points"])
    for i, p in enumerate(STATE["points"]):
        p["t"] = time.time() - (n - i) * CFG["interval_sec"]
    threading.Thread(target=sim_loop, daemon=True).start()
    port = int(os.environ.get("PORT", CFG["port"]))
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)  # このMacからのみ接続可
    print(f"AI湯守 デモ起動中: http://127.0.0.1:{port}/  (停止: Ctrl+C)")
    print("Claude API:", "利用可能(キー検出)" if os.environ.get("ANTHROPIC_API_KEY")
          else "キー未設定 → 定型文で動作します")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n停止しました。")


if __name__ == "__main__":
    main()
