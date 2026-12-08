"""Процессы и исходные поставки. Ключи словаря совпадают с таблицами SQLite."""
STAGES = ("load", "layout", "calculate", "write_staging", "publish")
QUOTA = 2

A_SOURCES = (
    "olb_rtsposition", "olb_rtsclients", "olb_rtscontract", "olb_rtsparameters",
    "cbonds_tradings_stocks",
)
B_SOURCES = (
    "calypso_live_trades", "calypso_trade", "calypso_rmdataitems", "calypso_repo_trades",
    "rudata_ratingshistory", "calypso_mrm_qrm_pao_check_livetrades", "calypso_riskmeasure",
    "calypso_riskmeasureelement", "calypso_pao_mortage_amortization",
    "calypso_marketdataexportreport_vtb_allcurvesquotes", "calypso_vtb_securities_positions",
    "cbonds_trading_grounds",
)
PROCESSES = {
    "A": ("Обеспечение клиентов", "A", A_SOURCES),
    "B_DAILY_VAR_99": ("Дневной VaR 99%", "B", B_SOURCES),
    "B_STRESS_TEST": ("Стресс-тест торговой книги", "B", B_SOURCES),
}
REQUIRED = {"A": A_SOURCES[:2], "B": ("calypso_live_trades", "calypso_rmdataitems")}
# Столбцы модели, контрольных связей и даты срезов. Остальные поля остаются в raw_row.
FIELDS = {
    "olb_rtsposition": "account instr_short cur_net price market_risk market_risk1 market_risk2 lk1 lk2 mat_date actualdate plan_net_pos_est",
    "olb_rtsclients": "account open_pos_limit actualdate",
    "olb_rtscontract": "instr_short base_a_group descrip go_buy go_sell actualdate",
    "olb_rtsparameters": "short_isin actualdate currency",
    "cbonds_tradings_stocks": "change_30_day overturn_rur trading_date",
    "calypso_live_trades": "trade_id product_type tradestatus book counterparty_attribute_inn pricer_npv_rub_cbr_amt value_date",
    "calypso_trade": "id ispositionid productfamily tradestatus value_date",
    "calypso_rmdataitems": "value valuedate tradeid elementid reportref",
    "calypso_repo_trades": "trade_id book repo_reverse repo_current_principal coll_value value_date",
    "rudata_ratingshistory": "inn rating_agency last change dt last_dt is_credit_rating is_archive",
    "calypso_mrm_qrm_pao_check_livetrades": "trade_id tradestatus value_date",
    "calypso_riskmeasure": "report oper_date",
    "calypso_riskmeasureelement": "id oper_date",
    "calypso_pao_mortage_amortization": "value_date",
    "calypso_marketdataexportreport_vtb_allcurvesquotes": "value_date",
    "calypso_vtb_securities_positions": "value_date",
    "cbonds_trading_grounds": "id operdate",
}
# Отсутствие этих полей делает поставку непригодной. Остальные столбцы нужны для контроля.
MODEL_FIELDS = {
    "olb_rtsposition": FIELDS["olb_rtsposition"],
    "olb_rtsclients": "account open_pos_limit",
    "olb_rtscontract": "instr_short base_a_group descrip go_buy go_sell",
    "cbonds_tradings_stocks": "change_30_day overturn_rur",
    "calypso_live_trades": FIELDS["calypso_live_trades"],
    "calypso_trade": "id ispositionid productfamily tradestatus",
    "calypso_rmdataitems": "value valuedate",
    "calypso_repo_trades": "trade_id book repo_reverse repo_current_principal coll_value",
    "rudata_ratingshistory": FIELDS["rudata_ratingshistory"],
    "calypso_mrm_qrm_pao_check_livetrades": "trade_id tradestatus",
}
DATE_COLUMNS = {
    **dict.fromkeys(A_SOURCES[:4], "actualdate"),
    "cbonds_tradings_stocks": "trading_date",
    **dict.fromkeys((B_SOURCES[0], B_SOURCES[1], B_SOURCES[3], B_SOURCES[5], *B_SOURCES[8:11]), "value_date"),
    "calypso_rmdataitems": "valuedate",
    "rudata_ratingshistory": "dt",
    "calypso_riskmeasure": "oper_date",
    "calypso_riskmeasureelement": "oper_date",
    "cbonds_trading_grounds": "operdate",
}
ALIASES = {
    "calypso_rmdataitems": "calypso_rmdataitems_0918",
    "calypso_riskmeasure": "calypso_riskmeasure_0918",
    "calypso_riskmeasureelement": "calypso_riskmeasureelement_0918",
    "calypso_marketdataexportreport_vtb_allcurvesquotes": "calypso_marketdataexportreport_vtb_allcurvesquotes2",
}

