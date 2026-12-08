"""Отдельный контрольный комплект CSV по формулам из документа моделей."""
import argparse
import csv
from pathlib import Path

from .catalog import FIELDS

AS_OF = "2024-07-01"
ACCOUNT = "00000001"
INSTRUMENT = "CUR1"


def write_table(directory, source, rows):
    path = directory / f"{source}.csv"
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, FIELDS[source].split(), delimiter=";")
        writer.writeheader()
        writer.writerows(rows)


def generate(directory):
    directory.mkdir(parents=True, exist_ok=True)
    write_table(directory, "olb_rtsposition", [
        dict(account=ACCOUNT, instr_short=INSTRUMENT, cur_net="10", price="2000", market_risk="0.10",
             market_risk1="0.15", market_risk2="0.25", lk1="15000", lk2="30000",
             mat_date="21000101", actualdate="20240701", plan_net_pos_est="20000"),
    ])
    write_table(directory, "olb_rtsclients", [dict(account=ACCOUNT, open_pos_limit="1500", actualdate=AS_OF)])
    write_table(directory, "olb_rtscontract", [
        dict(instr_short=INSTRUMENT, base_a_group="Денежная", descrip="Фьючерс",
             go_buy="200", go_sell="200", actualdate=AS_OF),
    ])
    write_table(directory, "olb_rtsparameters", [dict(short_isin=INSTRUMENT, currency="012", actualdate=AS_OF)])
    write_table(directory, "calypso_live_trades", [
        dict(trade_id=tid, product_type="Bond", tradestatus=state, book=book,
             pricer_npv_rub_cbr_amt=npv, value_date=AS_OF)
        for tid, state, book, npv in [
            ("T1","VERIFIED","X","1000000"), ("T2","VERIFIED","Y","-400000"),
            ("T3","VERIFIED","Y","200000"), ("T4","TERMINATED","X","500000"), ("T5","VERIFIED"," ",""),
        ]
    ])
    write_table(directory, "calypso_rmdataitems", [dict(value=value, valuedate=AS_OF) for value in ("10000","-25000","5000")])
    write_table(directory, "calypso_repo_trades", [
        dict(trade_id="R1", book="X", repo_reverse="RP", repo_current_principal="792000000",
             coll_value="-792000000", value_date=AS_OF),
        dict(trade_id="R2", book="Y", repo_reverse="RV", repo_current_principal="-60000000",
             coll_value="59000000", value_date=AS_OF),
    ])


def main():
    parser = argparse.ArgumentParser(description="Сгенерировать контрольные CSV, использовать отдельную папку")
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    if args.directory.exists() and any(args.directory.iterdir()):
        parser.exit(2, "Укажите пустую папку для контрольных CSV\n")
    generate(args.directory)
    print(args.directory.resolve())


if __name__ == "__main__":
    main()

