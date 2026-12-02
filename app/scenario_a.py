
import csv
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

# Источники сценария А: True = обязательный, False = необязательный
SCENARIO_A_SOURCES: Dict[str, bool] = {
    "olb_rtsposition": True,
    "olb_rtsclients": True,
    "olb_rtscontract": False,
    "olb_rtsparameters": False,
    "cbonds_tradings_stocks": False,
}

# Параметры модели
PARAMS = {
    "stress_horizon_scale": 1.0,
    "default_equity_shock": 0.20,
    "equity_shock_quantile": 0.01,
    "funds_synth_min": 0.6,
    "funds_synth_span": 1.6,
    "k_force_close": 0.7,
    "k_margin_call": 1.0,
    "hhi_alert": 0.5,
}

# Класс базового актива по коду продукта
CODE_CLASS = {}
for _c in ("Si", "Eu", "CR", "ED", "UC", "AU", "GU", "JP", "TR", "KZ", "AE",
           "USDRUBF", "CNYRUBF", "EURRUBF"):
    CODE_CLASS[_c] = "currency"
for _c in ("BR", "NG", "GD", "SV", "PD", "PT", "CU", "NA", "ZN", "SA", "GLDRUBF", "SLVRUBF"):
    CODE_CLASS[_c] = "commodity"
for _c in ("RI", "RM", "MX", "MM", "IMOEXF", "VI"):
    CODE_CLASS[_c] = "index"
GROUP_CLASS = {"Фондовая": "stock", "Денежная": "currency", "Товарная": "commodity"}

# Мини-набор для автотестов/CI
FALLBACK_POSITIONS: List[Dict[str, Any]] = [
    {"account": "RTS*0001", "instr_short": "SiH4", "mat_date": "2099-03-21", "cur_net": 10.0, "price": 90000.0,
     "market_risk": 0.10, "market_risk1": 0.20, "market_risk2": 0.40, "lk1": 500000.0, "lk2": 800000.0},
    {"account": "RTS*0001", "instr_short": "SRH4", "mat_date": "2099-03-21", "cur_net": -5.0, "price": 30000.0,
     "market_risk": 0.15, "market_risk1": 0.25, "market_risk2": 0.35, "lk1": 1000000.0, "lk2": 5000000.0},
    {"account": "RTS*0002", "instr_short": "BRG4", "mat_date": "2099-03-21", "cur_net": 4.0, "price": 7000.0,
     "market_risk": 0.20, "market_risk1": 0.25, "market_risk2": 0.30, "lk1": 10000.0, "lk2": 20000.0},
]
FALLBACK_FUNDS = {"RTS*0001": 300000.0, "RTS*0002": 3000.0}


def _to_float(val, default=0.0):
    if val is None:
        return default
    cleaned = str(val).strip().replace(" ", "").replace(",", ".")
    if not cleaned:
        return default
    try:
        return float(cleaned)
    except ValueError:
        return default


def _date10(val) -> str:
    s = str(val or "").strip()[:10]
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:]}"
    if "." in s and len(s) == 10:
        d, m, y = s.split(".")
        return f"{y}-{m}-{d}"
    return s


def _read_csv_semicolon(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter=";"))


_FUT = re.compile(r"^(.+?)[FGHJKMNQUVXZ]\d$")
_OPT = re.compile(r"^(.*?)(\d+)(B[A-X]\d)D?$")


def product_code(instr: str) -> str:
    """SiH4 → Si; SR28750BB4 → SR; CNYRUBF → CNYRUBF."""
    m = _OPT.match(instr)
    if m and m.group(1):
        return m.group(1)
    m = _FUT.match(instr)
    return m.group(1) if m else instr


def is_option(instr: str) -> bool:
    return bool(_OPT.match(instr))


def tiered_margin(v: float, lk1: float, lk2: float, r0: float, r1: float, r2: float) -> float:
    p0 = min(v, lk1)
    p1 = min(max(v - lk1, 0.0), max(lk2 - lk1, 0.0))
    p2 = max(v - lk2, 0.0)
    return p0 * r0 + p1 * r1 + p2 * r2


def _synthetic_u(account: str) -> float:
    return int(hashlib.sha256(account.encode()).hexdigest()[:8], 16) / 16 ** 8


class ScenarioAEngine:
    def __init__(self, data_dir="data", strict_dates=False, params: Optional[dict] = None):
        self.data_dir = Path(data_dir)
        self.strict_dates = strict_dates
        self.params = {**PARAMS, **(params or {})}
        self.raw_tables: Dict[str, list] = {}
        self.staged: Dict[str, Any] = {}
        self.quality_metrics: Dict[str, Any] = {}
        self.result: Dict[str, Any] = {}
        self.account_rows: List[Dict[str, Any]] = []

    def _find_csv(self, name):
        if not self.data_dir.exists():
            return None
        exact = self.data_dir / f"{name}.csv"
        if exact.exists():
            return exact
        for p in sorted(self.data_dir.glob("*.csv")):
            if name in p.name:
                return p
        return None

    #этап 1: load
    def load(self, business_date: str):
        missing, skipped, date_mismatches = [], [], {}
        for src, required in SCENARIO_A_SOURCES.items():
            path = self._find_csv(src)
            if not path:
                (missing if required else skipped).append(src)
                continue
            rows = _read_csv_semicolon(path)
            self.raw_tables[src] = rows
            dates = {_date10(r.get("actualdate") or r.get("operdate") or r.get("trading_date"))
                     for r in rows[:100]} - {""}
            if dates and business_date not in dates:
                date_mismatches[src] = sorted(dates)
        mode = "csv" if self.raw_tables else "fallback_demo"
        self.quality_metrics["load"] = {
            "mode": mode, "loaded_tables": len(self.raw_tables),
            "rows": {k: len(v) for k, v in self.raw_tables.items()},
            "missing_required": missing, "missing_optional": skipped,
            "date_mismatches": date_mismatches,
        }
        if missing and self.raw_tables:
            raise ValueError(f"Нет обязательных источников Сценария А: {missing}")
        if self.strict_dates and date_mismatches:
            raise ValueError(f"Конфликт дат в источниках Сценария А: {date_mismatches}")

    #этап 2: layout / validate
    def layout(self):
        """Раскладка: чистка, единые ключи, справочник классов, средства клиентов, калибровка шока."""
        p = self.params
        q: Dict[str, Any] = {}
        if not self.raw_tables:
            positions = [dict(r, expired=False) for r in FALLBACK_POSITIONS]
            funds_exact, funds_group, equity_shock = dict(FALLBACK_FUNDS), {}, p["default_equity_shock"]
            go_by_instr, class_by_instr = {}, {}
            q.update(mode="fallback_demo")
        else:
            raw_pos = self.raw_tables["olb_rtsposition"]
            data_date = _date10(raw_pos[0].get("operdate")) if raw_pos else ""
            seen, positions = set(), []
            dup = zero = bad_price = expired = bad_rates = bad_notional = 0
            for r in raw_pos:
                key = (r["account"].strip(), r["instr_short"].strip())
                if key in seen:
                    dup += 1
                    continue
                seen.add(key)
                net, price = _to_float(r["cur_net"]), _to_float(r["price"])
                if net == 0:
                    zero += 1
                    continue
                if price <= 0:
                    bad_price += 1
                    continue
                rates = sorted([_to_float(r["market_risk"]), _to_float(r["market_risk1"]),
                                _to_float(r["market_risk2"])])
                if rates != [_to_float(r["market_risk"]), _to_float(r["market_risk1"]), _to_float(r["market_risk2"])]:
                    bad_rates += 1
                est = _to_float(r.get("plan_net_pos_est"))
                if abs(net * price - est) > 1e-6 * max(1.0, abs(est)):
                    bad_notional += 1
                is_exp = bool(data_date) and _date10(r["mat_date"]) < data_date
                expired += is_exp
                positions.append({
                    "account": key[0], "instr_short": key[1], "mat_date": _date10(r["mat_date"]),
                    "cur_net": net, "price": price, "market_risk": rates[0], "market_risk1": rates[1],
                    "market_risk2": rates[2], "lk1": _to_float(r["lk1"]), "lk2": _to_float(r["lk2"]),
                    "expired": is_exp,
                })
            q.update(mode="csv", data_date=data_date, positions_in=len(raw_pos), positions_used=len(positions),
                     duplicates_skipped=dup, zero_net_skipped=zero, bad_price_skipped=bad_price,
                     expired_flagged=expired, rates_reordered=bad_rates, notional_mismatch=bad_notional)

            funds_exact, funds_group, cl_seen, cl_dup = {}, defaultdict(float), set(), 0
            for r in self.raw_tables["olb_rtsclients"]:
                acc = r["account"].strip()
                if acc in cl_seen:
                    cl_dup += 1
                    continue
                cl_seen.add(acc)
                e = max(_to_float(r["open_pos_limit"]), 0.0)
                funds_exact[acc] = e
                funds_group[acc[:8]] += e
            q["clients"] = {"accounts": len(funds_exact), "duplicates_skipped": cl_dup}

            # справочник классов и ГО биржи
            go_by_instr, class_by_instr = {}, {}
            for r in self.raw_tables.get("olb_rtscontract", []):
                ins = r["instr_short"].strip()
                class_by_instr[ins] = GROUP_CLASS.get(r.get("base_a_group"), "stock")
                go_by_instr[ins] = (_to_float(r["go_buy"]), _to_float(r["go_sell"]))

            #калибровка
            equity_shock = p["default_equity_shock"]
            changes = sorted(_to_float(r["change_30_day"], None) for r in self.raw_tables.get("cbonds_tradings_stocks", [])
                             if _to_float(r.get("overturn_rur")) > 0 and str(r.get("change_30_day", "")).strip() != ""
                             and _to_float(r.get("last_price")) > 0)
            if len(changes) >= 50:
                idx = max(int(len(changes) * p["equity_shock_quantile"]), 0)
                equity_shock = min(max(-changes[idx], 0.05), 0.60)   # ограничение от выбросов
                q["equity_shock_calibration"] = {"liquid_stocks": len(changes), "shock": round(equity_shock, 4)}

        for pos in positions:
            code = product_code(pos["instr_short"])
            pos["code"] = code
            pos["is_option"] = is_option(pos["instr_short"])
            pos["asset_class"] = (class_by_instr.get(pos["instr_short"]) or CODE_CLASS.get(code) or "stock")
        self.staged = {"positions": positions, "funds_exact": funds_exact, "funds_group": dict(funds_group),
                       "equity_shock": equity_shock, "go_by_instr": go_by_instr}
        self.quality_metrics["layout"] = q

    validate = layout

    #этап 3: calculate
    def _shock(self, pos) -> float:
        base = pos["market_risk1"]
        if pos["asset_class"] == "stock":
            base = max(base, self.staged["equity_shock"])
        return min(base * self.params["stress_horizon_scale"], 1.0)

    def calculate(self, process_id: str, business_date: str):
        p, st = self.params, self.staged
        by_acc: Dict[str, list] = defaultdict(list)
        for pos in st["positions"]:
            by_acc[pos["account"]].append(pos)

        rows, bench_im, bench_go, bench_n = [], 0.0, 0.0, 0
        for acc, plist in by_acc.items():
            im = gross = long_v = short_v = 0.0
            cls_net: Dict[str, float] = defaultdict(float)
            by_code: Dict[str, float] = defaultdict(float)
            above_lk1, max_util, opt_cnt = 0, 0.0, 0
            for pos in plist:
                v = abs(pos["cur_net"]) * pos["price"]
                pos["value"] = v
                pos["im"] = tiered_margin(v, pos["lk1"], pos["lk2"], pos["market_risk"],
                                          pos["market_risk1"], pos["market_risk2"])
                im += pos["im"]
                gross += v
                by_code[pos["code"]] += v
                if pos["cur_net"] > 0:
                    long_v += v
                else:
                    short_v += v
                if v > pos["lk1"] > 0:
                    above_lk1 += 1
                if pos["lk1"] > 0:
                    max_util = max(max_util, v / pos["lk1"])
                if pos["is_option"]:
                    opt_cnt += 1
                else:
                    sign = 1.0 if pos["cur_net"] > 0 else -1.0
                    cls_net[pos["asset_class"]] += sign * v * self._shock(pos)
                go = st["go_by_instr"].get(pos["instr_short"])
                if go and not pos["is_option"]:
                    bench_im += pos["im"]
                    bench_go += abs(pos["cur_net"]) * (go[0] if pos["cur_net"] > 0 else go[1])
                    bench_n += 1
            stress = sum(abs(x) for x in cls_net.values())
            hhi = sum((x / gross) ** 2 for x in by_code.values()) if gross else 0.0

            if acc in st["funds_exact"]:
                funds, src = st["funds_exact"][acc], "clients_exact"
            elif len(acc) == 8 and acc in st["funds_group"]:
                funds, src = st["funds_group"][acc], "clients_group"
            else:
                funds = im * (p["funds_synth_min"] + p["funds_synth_span"] * _synthetic_u(acc))
                src = "synthetic"
            k = funds / im if im > 0 else float("inf")
            if k < p["k_force_close"]:
                status = "FORCE_CLOSE"
            elif k < p["k_margin_call"]:
                status = "MARGIN_CALL"
            elif funds < im + stress:
                status = "STRESS_WARNING"
            else:
                status = "OK"
            rows.append({
                "account": acc, "positions": len(plist), "options": opt_cnt,
                "gross_value": round(gross, 2), "long_value": round(long_v, 2), "short_value": round(short_v, 2),
                "required_margin": round(im, 2), "stress_loss": round(stress, 2),
                "funds": round(funds, 2), "funds_source": src,
                "coverage_k": round(k, 4) if k != float("inf") else None,
                "shortfall": round(max(im - funds, 0.0), 2),
                "stress_shortfall": round(max(im + stress - funds, 0.0), 2),
                "hhi": round(hhi, 4), "concentration_flag": len(plist) >= 3 and hhi > p["hhi_alert"],
                "positions_above_lk1": above_lk1, "max_lk1_utilization": round(max_util, 4),
                "status": status,
            })
        self.account_rows = sorted(rows, key=lambda r: r["shortfall"], reverse=True)

        status_cnt: Dict[str, int] = defaultdict(int)
        for r in rows:
            status_cnt[r["status"]] += 1
        im_by_class: Dict[str, float] = defaultdict(float)
        for pos in st["positions"]:
            im_by_class[pos["asset_class"]] += pos["im"]
        real = [r for r in rows if r["funds_source"] != "synthetic"]
        self.result = {
            "process_id": process_id, "scenario": "A_BROKER", "business_date": business_date,
            "data_date": self.quality_metrics["layout"].get("data_date", ""),
            "accounts": len(rows), "positions": len(st["positions"]),
            "total_gross_value_rub": round(sum(r["gross_value"] for r in rows), 2),
            "total_required_margin_rub": round(sum(r["required_margin"] for r in rows), 2),
            "total_stress_loss_rub": round(sum(r["stress_loss"] for r in rows), 2),
            "total_shortfall_rub": round(sum(r["shortfall"] for r in rows), 2),
            "market_risk_metric_rub": round(sum(r["required_margin"] + r["stress_loss"] for r in rows), 2),
            "accounts_by_status": dict(status_cnt),
            "required_margin_by_asset_class": {k: round(v, 2) for k, v in im_by_class.items()},
            "concentration_alerts": sum(1 for r in rows if r["concentration_flag"]),
            "accounts_with_real_funds": len(real), "accounts_with_synthetic_funds": len(rows) - len(real),
            "benchmark_vs_exchange_go": ({"matched_futures": bench_n,
                                          "model_im_to_exchange_go": round(bench_im / bench_go, 4)}
                                         if bench_go else None),
            "equity_shock": round(st["equity_shock"], 4),
            "params": p,
            "top_accounts_by_shortfall": self.account_rows[:10],
            "quality_metrics": self.quality_metrics,
        }

    #этап 4: write_staging
    def write_staging(self, staging_path, task_id):
        target = Path(staging_path) if staging_path else Path("staging") / task_id
        target.mkdir(parents=True, exist_ok=True)
        out = target / "broker_risk_result.json"
        out.write_text(json.dumps(self.result, ensure_ascii=False, indent=2), encoding="utf-8")
        if self.account_rows:
            with open(target / "broker_risk_by_account.csv", "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(self.account_rows[0].keys()), delimiter=";")
                w.writeheader()
                w.writerows(self.account_rows)
        return str(out)

    #этап 5: publish
    def publish(self, staged_file):
        self.result["published"] = True
        self.result["artifact_path"] = staged_file
        return self.result


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Сценарий А: расчёт без оркестратора")
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--date", default="2026-11-23")
    ap.add_argument("--out", default="staging/scenario_a_cli")
    a = ap.parse_args()
    eng = ScenarioAEngine(a.data_dir)
    eng.load(a.date)
    eng.layout()
    eng.calculate("BR-01", a.date)
    path = eng.write_staging(a.out, "cli")
    eng.publish(path)
    r = eng.result
    print(f"счетов: {r['accounts']}, позиций: {r['positions']}")
    print(f"ГО (модель): {r['total_required_margin_rub']:,.0f} ₽; стресс: {r['total_stress_loss_rub']:,.0f} ₽; "
          f"дефицит: {r['total_shortfall_rub']:,.0f} ₽")
    print("статусы:", r["accounts_by_status"])
    print("результат:", path)
