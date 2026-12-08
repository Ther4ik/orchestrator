"""Сценарий A. Раскладка позиций и обеспечение по счетам."""
from collections import Counter, defaultdict
from datetime import date
from statistics import median

from .calculation import Calculation, ZERO, coverage, day, missing, number, quantile, ratio
from .synthetic import synthetic_funds

GROUP_CLASS = {"Денежная": "currency", "Фондовая": "stock", "Товарная": "commodity"}
RISK_FIELDS = ("price", "market_risk", "market_risk1", "market_risk2", "lk1", "lk2")
STATUSES = ("FORCE_CLOSE", "MARGIN_CALL", "STRESS_WARNING", "OK")


def tiered_margin(value, lk1, lk2, r0, r1, r2):
    lk2 = max(lk1, lk2)
    return r0 * min(value, lk1) + r1 * min(max(value - lk1, ZERO), lk2 - lk1) + r2 * max(value - lk2, ZERO)


class ScenarioAEngine(Calculation):
    scenario = "A"

    def layout(self):
        self.check_dates("olb_rtsposition")
        business_date = date.fromisoformat(self.as_of)
        raw_positions = self.tables["olb_rtsposition"]
        contracts = {}
        for row in self.tables["olb_rtscontract"]:
            if not missing(row["instr_short"]):
                contracts.setdefault(row["instr_short"], row)
        self.metrics["contract_duplicates_or_missing_key"] = len(self.tables["olb_rtscontract"]) - len(contracts)
        clients = {}
        duplicate_clients = 0
        client_keys = set()
        for row in self.tables["olb_rtsclients"]:
            account = row["account"]
            if missing(account):
                continue
            duplicate_clients += account in client_keys
            client_keys.add(account)
            funds = number(row["open_pos_limit"])
            if funds is not None:
                clients.setdefault(account, max(funds, ZERO))
        self.clients = clients
        self.prefix_funds = defaultdict(lambda: ZERO)
        for account, funds in clients.items():
            if len(account) > 8:
                self.prefix_funds[account[:8]] += funds
        self.metrics["duplicate_client_accounts"] = duplicate_clients

        coverage(self.metrics, "coverage.positions_clients", (r["account"] for r in raw_positions), client_keys)
        coverage(self.metrics, "coverage.positions_contract", (r["instr_short"] for r in raw_positions), contracts)
        coverage(self.metrics, "coverage.positions_parameters", (r["instr_short"] for r in raw_positions),
                 {r["short_isin"] for r in self.tables["olb_rtsparameters"] if not missing(r["short_isin"])})

        quotes = [(number(r["change_30_day"]), number(r["overturn_rur"]))
                  for r in self.tables["cbonds_tradings_stocks"]]
        eligible = [(change, turnover) for change, turnover in quotes
                    if change is not None and turnover is not None and turnover > ZERO]
        self.metrics["stock_invalid_quotes"] = len(quotes) - len(eligible)
        self.metrics["stock_scale_warning"] = any(abs(change) > self.p("stock_scale_warning") for change, _ in eligible)
        self.stock_shock = self.p("stock_shock_default")
        if len(eligible) >= self.p("stock_min_observations"):
            threshold = quantile([turnover for _, turnover in eligible], self.p("liquid_quantile"))
            changes = [change for change, turnover in eligible if turnover >= threshold]
            self.stock_shock = min(max(abs(quantile(changes, self.p("percentile"))),
                                       self.p("stress_floor")), self.p("stress_cap"))
        self.metrics["stock_shock"] = self.stock_shock

        self.positions = defaultdict(list)
        counts = dict.fromkeys(("duplicates", "zero_positions", "expired", "bad_params", "invalid_maturity",
                                "rates_out_of_order", "limits_out_of_order", "negative_funds_rows"), 0)
        counts["negative_funds_rows"] = sum(
            number(r["open_pos_limit"]) is not None and number(r["open_pos_limit"]) < ZERO
            for r in self.tables["olb_rtsclients"]
        )
        seen = set()
        relative_errors = []
        matched = used = 0
        for row in raw_positions:
            key = row["raw_row"]
            if key in seen:
                counts["duplicates"] += 1
                continue
            seen.add(key)
            quantity = number(row["cur_net"])
            if quantity == ZERO:
                counts["zero_positions"] += 1
                continue
            maturity = day(row["mat_date"])
            if maturity and maturity.year not in (1970, 2100) and maturity < business_date:
                counts["expired"] += 1
                continue
            if maturity is None and not missing(row["mat_date"]):
                counts["invalid_maturity"] += 1
            params = [number(row[field]) for field in RISK_FIELDS]
            if quantity is None or any(value is None or value < ZERO for value in params) or missing(row["account"]):
                counts["bad_params"] += 1
                continue
            price, r0, r1, r2, lk1, lk2 = params
            counts["rates_out_of_order"] += r0 > r1 or r1 > r2
            counts["limits_out_of_order"] += lk2 < lk1
            value = abs(quantity) * price
            estimate = number(row["plan_net_pos_est"])
            if estimate is not None and value:
                relative_errors.append(abs(estimate - quantity * price) / value)
            contract = contracts.get(row["instr_short"])
            matched += contract is not None
            used += 1
            group = GROUP_CLASS.get((contract["base_a_group"] or "").strip(), "unknown") if contract else "unknown"
            is_option = contract and "опцион" in (contract["descrip"] or "").casefold()
            go = number(contract["go_buy" if quantity > ZERO else "go_sell"]) if contract else None
            self.positions[row["account"]].append((row["instr_short"], value, quantity, r0, r1, r2,
                                                    lk1, lk2, group, is_option, go))
        self.metrics.update(counts)
        self.metrics["plan_relative_error"] = {
            "count": len(relative_errors), "mean": sum(relative_errors, ZERO) / len(relative_errors) if relative_errors else None,
            "max": max(relative_errors, default=None),
        }
        self.contract_coverage = ratio(matched, used)

    def calculate(self):
        accounts = []
        for account, positions in self.positions.items():
            im = ZERO
            stress = defaultdict(lambda: ZERO)
            instruments = defaultdict(lambda: ZERO)
            loads, go_ratios = [], []
            for instrument, value, quantity, r0, r1, r2, lk1, lk2, group, option, go in positions:
                margin = tiered_margin(value, lk1, lk2, r0, r1, r2)
                im += margin
                instruments[instrument] += value
                if lk1 > ZERO:
                    loads.append(value / lk1)
                if go is not None and go > ZERO:
                    go_ratios.append(margin / (abs(quantity) * go))
                if not option:
                    shock = max(self.stock_shock, r1) if group == "stock" else r1
                    stress[group] += value.copy_sign(quantity) * shock
            if not im:
                continue
            loss = sum(map(abs, stress.values()), ZERO)
            if account in self.clients:
                funds, source = self.clients[account], "matched"
            elif len(account) == 8 and account in self.prefix_funds:
                funds, source = self.prefix_funds[account], "prefix"
            else:
                funds, source = synthetic_funds(account, im, self.p("synth_a"), self.p("synth_b")), "synthetic"
            k = funds / im
            if k < self.p("k_force_close"):
                status = "FORCE_CLOSE"
            elif k < self.p("k_margin_call"):
                status = "MARGIN_CALL"
            else:
                status = "STRESS_WARNING" if funds < im + loss else "OK"
            gross = sum(instruments.values(), ZERO)
            hhi = sum((value / gross) ** 2 for value in instruments.values()) if gross else None
            concentration = (len(instruments) >= self.p("hhi_min_positions") and hhi is not None
                             and hhi > self.p("hhi_threshold"))
            accounts.append(dict(
                account=account, positions_count=len(positions), im=im, stress=loss, funds=funds,
                funds_source=source, k=k, status=status, deficit=max(im-funds, ZERO),
                stress_gap=max(im+loss-funds, ZERO), hhi=hhi, concentration=concentration,
                lk1_load=max(loads, default=None), go_ratio_median=median(go_ratios) if go_ratios else None,
            ))

        actual = [row for row in accounts if row["funds_source"] != "synthetic"]
        synthetic = [row for row in accounts if row["funds_source"] == "synthetic"]
        totals = Counter(row["status"] for row in accounts)
        self.metrics["funds_source"] = Counter(row["funds_source"] for row in accounts)
        summary = dict(
            as_of_date=self.as_of, accounts_count=len(accounts),
            **{status.lower(): totals[status] for status in STATUSES},
            **{f"{key}_total": sum((r[key] for r in actual), ZERO) for key in ("im", "stress", "funds", "deficit")},
            contract_coverage=self.contract_coverage, real_funds_share=ratio(len(actual), len(accounts)),
            synthetic_accounts=len(synthetic),
            **{f"synthetic_{key}": sum((r[key] for r in synthetic), ZERO) for key in ("im", "stress", "funds", "deficit")},
            synthetic_statuses=Counter(row["status"] for row in synthetic),
        )
        return {"result_a_summary": [summary], "result_a_accounts": sorted(accounts, key=lambda row: row["account"])}

