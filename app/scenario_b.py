"""Сценарий B. Общая раскладка для независимых процессов VaR и стресс-теста."""
from collections import Counter, defaultdict
from datetime import datetime, timezone

from .calculation import Calculation, ZERO, coverage, day, missing, number, ratio


def flag(value):
    return value.strip().lower() if value is not None else ""


def timestamp(value):
    if missing(value):
        return 0
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError:
        parsed_day = day(value)
        if parsed_day is None:
            return 0
        
        parsed = datetime.combine(parsed_day, datetime.min.time())
    parsed = parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed
    utc = parsed.astimezone(timezone.utc)
    
    return (((utc.toordinal() * 24 + utc.hour) * 60 + utc.minute) * 60 + utc.second) * 1000000 + utc.microsecond


class ScenarioBEngine(Calculation):
    scenario = "B"

    def layout(self):
        self.check_dates("calypso_live_trades")
        if self.params["multi_view_policy"] != "keep_all":
            raise ValueError("Модель B задаёт только политику multi_view_policy=keep_all")
        trades = self.tables["calypso_live_trades"]
        excluded_status = {text.upper() for text in self.params["excluded_status"]}
        excluded_type = {text.casefold() for text in self.params["excluded_product_type"]}
        ref = {}
        for row in self.tables["calypso_trade"]:
            if flag(row["ispositionid"]) in {"false", "0", "f"} and not missing(row["id"]):
                ref.setdefault(row["id"], row)
        valid_ratings = defaultdict(list)
        for row in self.tables["rudata_ratingshistory"]:
            if (not missing(row["inn"]) and not missing(row["last"])
                    and flag(row["is_credit_rating"]) in {"1", "true", "t"}
                    and flag(row["is_archive"]) in {"0", "false", "f"}
                    and all("снят" not in (row[col] or "").casefold() for col in ("last", "change"))):
                valid_ratings[row["inn"]].append(row)

        def rating_key(row):
            return (-timestamp(row["dt"]), -timestamp(row["last_dt"]),
                    row["rating_agency"] or "", row["last"])

        ratings = {inn: min(rows, key=rating_key) for inn, rows in valid_ratings.items()}
        ids = {row["trade_id"] for row in trades if not missing(row["trade_id"])}
        self.check_coverage = coverage(self.metrics, "coverage.control_trade_id", sorted(ids), {
            row["trade_id"] for row in self.tables["calypso_mrm_qrm_pao_check_livetrades"] if not missing(row["trade_id"])
        })
        coverage(self.metrics, "coverage.live_trade_ref", (r["trade_id"] for r in trades), ref)
        coverage(self.metrics, "coverage.rm_element", (r["elementid"] for r in self.tables["calypso_rmdataitems"]),
                 {r["id"] for r in self.tables["calypso_riskmeasureelement"] if not missing(r["id"])})
        coverage(self.metrics, "coverage.rm_trade", (r["tradeid"] for r in self.tables["calypso_rmdataitems"]), ids)
        coverage(self.metrics, "coverage.rm_report", (r["reportref"] for r in self.tables["calypso_rmdataitems"]),
                 {r["report"] for r in self.tables["calypso_riskmeasure"] if not missing(r["report"])})

        counts = dict.fromkeys(("excluded_status", "excluded_product_type", "excluded_ref_status",
                                "duplicates", "npv_missing", "unknown_book"), 0)
        self.trades = []
        seen = set()
        views = defaultdict(set)
        for row in trades:
            if flag(row["tradestatus"]).upper() in excluded_status:
                counts["excluded_status"] += 1
                continue
            if flag(row["product_type"]) in excluded_type:
                counts["excluded_product_type"] += 1
                continue
            other = ref.get(row["trade_id"], {})
            if flag(other.get("tradestatus")).upper() in excluded_status:
                counts["excluded_ref_status"] += 1
                continue
            # В составной ключ входит полная value_date, включая время, если оно имеется.
            key = (row["trade_id"], row["product_type"], row["value_date"])
            if key in seen:
                counts["duplicates"] += 1
                continue
            seen.add(key)
            views[row["trade_id"]].add(row["product_type"])
            book = row["book"].strip() if not missing(row["book"]) else "UNKNOWN"
            counts["unknown_book"] += book == "UNKNOWN"
            npv = number(row["pricer_npv_rub_cbr_amt"])
            counts["npv_missing"] += npv is None
            rating = ratings.get(row["counterparty_attribute_inn"], {})
            self.trades.append({
                "book": book, "npv": npv, "inn": row["counterparty_attribute_inn"],
                "productfamily": other.get("productfamily"), "rating": rating.get("last"),
                "rating_agency": rating.get("rating_agency"),
            })
        self.metrics.update(counts)
        self.metrics["multi_view_trades"] = sum(len(items) > 1 for items in views.values())
        self.metrics["multi_view_rows"] = sum(len(views[key[0]]) > 1 for key in seen)
        counterparties = {item["inn"] for item in self.trades if not missing(item["inn"])}
        self.rating_coverage = coverage(self.metrics, "coverage.ratings", sorted(counterparties), ratings)
        self.metrics["rating_agencies"] = Counter(row["rating_agency"] for row in self.trades if row["rating_agency"])
        self.metrics["product_families"] = Counter(row["productfamily"] for row in self.trades if row["productfamily"])

        sensitivities = [number(row["value"]) for row in self.tables["calypso_rmdataitems"]]
        self.metrics["sensitivity_missing"] = sensitivities.count(None)
        self.sensitivities = [value for value in sensitivities if value is not None]
        self.repo = []
        repo = self.tables["calypso_repo_trades"]
        for row in repo:
            principal = number(row["repo_current_principal"])
            collateral = number(row["coll_value"])
            if principal is not None and collateral is not None:
                self.repo.append((row["repo_reverse"] or "UNKNOWN", (row["book"] or "").strip() or "UNKNOWN",
                                  principal + collateral))
        self.metrics["repo_missing"] = len(repo) - len(self.repo)

    def calculate(self):
        if not self.sensitivities:
            raise ValueError("Нет числовых чувствительностей")
        books = defaultdict(list)
        for row in self.trades:
            values = books[row["book"]]
            if row["npv"] is not None:
                values.append(row["npv"])
        values = [value for items in books.values() for value in items]
        if self.trades and not values:
            raise ValueError("Все NPV по отобранным сделкам отсутствуют")
        totals = {book: sum(items, ZERO) for book, items in books.items() if items}
        ranked = sorted(totals, key=lambda book: (-abs(totals[book]), book))
        base = sum((abs(totals[book]) for book in ranked), ZERO)
        rankings = {book: index for index, book in enumerate(ranked[:int(self.p("top_books"))], 1)}
        book_rows = [dict(book=book, npv_b=totals[book],
                          share_b=ratio(abs(totals[book]), base), rank_abs_npv=rankings.get(book))
                     for book in ranked]
        book_rows.extend(dict(book=book, npv_b=None, share_b=None, rank_abs_npv=None)
                         for book in sorted(set(books) - set(ranked)))
        repo_groups = defaultdict(lambda: ZERO)
        for direction, book, net in self.repo:
            repo_groups["direction", direction] += net
            repo_groups["book", book] += net
        repo_rows = [dict(group_type=kind, group_key=key, net_repo=net)
                     for (kind, key), net in sorted(repo_groups.items())]
        npv = sum(values, ZERO)
        sensitivity = sum(map(abs, self.sensitivities), ZERO)
        multiplier = self.p(self.process)
        summary = dict(
            as_of_date=self.as_of, trades_used=len(self.trades), npv_missing=self.metrics["npv_missing"],
            npv_total=npv, gross=sum(map(abs, values), ZERO), s_total=sensitivity,
            process_id=self.process, multiplier=multiplier,
            risk_value=(abs(npv) * self.p("k_npv") + sensitivity * self.p("z")) * multiplier,
            net_repo_total=sum((value for _, _, value in self.repo), ZERO) if self.repo else None,
            rating_coverage=self.rating_coverage, check_coverage=self.check_coverage,
        )
        return {"result_b_summary": [summary], "result_b_books": book_rows, "result_b_repo": repo_rows}

