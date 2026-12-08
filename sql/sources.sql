-- Source projection. CSV values, identifiers and dates are stored as TEXT.

CREATE TABLE IF NOT EXISTS olb_rtsposition (
    version INTEGER NOT NULL, row_no INTEGER NOT NULL, synthetic_flag INTEGER NOT NULL CHECK (synthetic_flag IN (0, 1)),
    raw_row TEXT NOT NULL,
    "account" TEXT,
    "instr_short" TEXT,
    "cur_net" TEXT,
    "price" TEXT,
    "market_risk" TEXT,
    "market_risk1" TEXT,
    "market_risk2" TEXT,
    "lk1" TEXT,
    "lk2" TEXT,
    "mat_date" TEXT,
    "actualdate" TEXT,
    "plan_net_pos_est" TEXT,
    source_table TEXT GENERATED ALWAYS AS ('olb_rtsposition') STORED,
    PRIMARY KEY (version, row_no),
    FOREIGN KEY (source_table, version) REFERENCES source_release
);

CREATE TABLE IF NOT EXISTS olb_rtsclients (
    version INTEGER NOT NULL, row_no INTEGER NOT NULL, synthetic_flag INTEGER NOT NULL CHECK (synthetic_flag IN (0, 1)),
    raw_row TEXT NOT NULL,
    "account" TEXT,
    "open_pos_limit" TEXT,
    "actualdate" TEXT,
    source_table TEXT GENERATED ALWAYS AS ('olb_rtsclients') STORED,
    PRIMARY KEY (version, row_no),
    FOREIGN KEY (source_table, version) REFERENCES source_release
);

CREATE TABLE IF NOT EXISTS olb_rtscontract (
    version INTEGER NOT NULL, row_no INTEGER NOT NULL, synthetic_flag INTEGER NOT NULL CHECK (synthetic_flag IN (0, 1)),
    raw_row TEXT NOT NULL,
    "instr_short" TEXT,
    "base_a_group" TEXT,
    "descrip" TEXT,
    "go_buy" TEXT,
    "go_sell" TEXT,
    "actualdate" TEXT,
    source_table TEXT GENERATED ALWAYS AS ('olb_rtscontract') STORED,
    PRIMARY KEY (version, row_no),
    FOREIGN KEY (source_table, version) REFERENCES source_release
);

CREATE TABLE IF NOT EXISTS olb_rtsparameters (
    version INTEGER NOT NULL, row_no INTEGER NOT NULL, synthetic_flag INTEGER NOT NULL CHECK (synthetic_flag IN (0, 1)),
    raw_row TEXT NOT NULL,
    "short_isin" TEXT,
    "actualdate" TEXT,
    "currency" TEXT,
    source_table TEXT GENERATED ALWAYS AS ('olb_rtsparameters') STORED,
    PRIMARY KEY (version, row_no),
    FOREIGN KEY (source_table, version) REFERENCES source_release
);

CREATE TABLE IF NOT EXISTS cbonds_tradings_stocks (
    version INTEGER NOT NULL, row_no INTEGER NOT NULL, synthetic_flag INTEGER NOT NULL CHECK (synthetic_flag IN (0, 1)),
    raw_row TEXT NOT NULL,
    "change_30_day" TEXT,
    "overturn_rur" TEXT,
    "trading_date" TEXT,
    source_table TEXT GENERATED ALWAYS AS ('cbonds_tradings_stocks') STORED,
    PRIMARY KEY (version, row_no),
    FOREIGN KEY (source_table, version) REFERENCES source_release
);

CREATE TABLE IF NOT EXISTS calypso_live_trades (
    version INTEGER NOT NULL, row_no INTEGER NOT NULL, synthetic_flag INTEGER NOT NULL CHECK (synthetic_flag IN (0, 1)),
    raw_row TEXT NOT NULL,
    "trade_id" TEXT,
    "product_type" TEXT,
    "tradestatus" TEXT,
    "book" TEXT,
    "counterparty_attribute_inn" TEXT,
    "pricer_npv_rub_cbr_amt" TEXT,
    "value_date" TEXT,
    source_table TEXT GENERATED ALWAYS AS ('calypso_live_trades') STORED,
    PRIMARY KEY (version, row_no),
    FOREIGN KEY (source_table, version) REFERENCES source_release
);

CREATE TABLE IF NOT EXISTS calypso_trade (
    version INTEGER NOT NULL, row_no INTEGER NOT NULL, synthetic_flag INTEGER NOT NULL CHECK (synthetic_flag IN (0, 1)),
    raw_row TEXT NOT NULL,
    "id" TEXT,
    "ispositionid" TEXT,
    "productfamily" TEXT,
    "tradestatus" TEXT,
    "value_date" TEXT,
    source_table TEXT GENERATED ALWAYS AS ('calypso_trade') STORED,
    PRIMARY KEY (version, row_no),
    FOREIGN KEY (source_table, version) REFERENCES source_release
);

CREATE TABLE IF NOT EXISTS calypso_rmdataitems (
    version INTEGER NOT NULL, row_no INTEGER NOT NULL, synthetic_flag INTEGER NOT NULL CHECK (synthetic_flag IN (0, 1)),
    raw_row TEXT NOT NULL,
    "value" TEXT,
    "valuedate" TEXT,
    "tradeid" TEXT,
    "elementid" TEXT,
    "reportref" TEXT,
    source_table TEXT GENERATED ALWAYS AS ('calypso_rmdataitems') STORED,
    PRIMARY KEY (version, row_no),
    FOREIGN KEY (source_table, version) REFERENCES source_release
);

CREATE TABLE IF NOT EXISTS calypso_repo_trades (
    version INTEGER NOT NULL, row_no INTEGER NOT NULL, synthetic_flag INTEGER NOT NULL CHECK (synthetic_flag IN (0, 1)),
    raw_row TEXT NOT NULL,
    "trade_id" TEXT,
    "book" TEXT,
    "repo_reverse" TEXT,
    "repo_current_principal" TEXT,
    "coll_value" TEXT,
    "value_date" TEXT,
    source_table TEXT GENERATED ALWAYS AS ('calypso_repo_trades') STORED,
    PRIMARY KEY (version, row_no),
    FOREIGN KEY (source_table, version) REFERENCES source_release
);

CREATE TABLE IF NOT EXISTS rudata_ratingshistory (
    version INTEGER NOT NULL, row_no INTEGER NOT NULL, synthetic_flag INTEGER NOT NULL CHECK (synthetic_flag IN (0, 1)),
    raw_row TEXT NOT NULL,
    "inn" TEXT,
    "rating_agency" TEXT,
    "last" TEXT,
    "change" TEXT,
    "dt" TEXT,
    "last_dt" TEXT,
    "is_credit_rating" TEXT,
    "is_archive" TEXT,
    source_table TEXT GENERATED ALWAYS AS ('rudata_ratingshistory') STORED,
    PRIMARY KEY (version, row_no),
    FOREIGN KEY (source_table, version) REFERENCES source_release
);

CREATE TABLE IF NOT EXISTS calypso_mrm_qrm_pao_check_livetrades (
    version INTEGER NOT NULL, row_no INTEGER NOT NULL, synthetic_flag INTEGER NOT NULL CHECK (synthetic_flag IN (0, 1)),
    raw_row TEXT NOT NULL,
    "trade_id" TEXT,
    "tradestatus" TEXT,
    "value_date" TEXT,
    source_table TEXT GENERATED ALWAYS AS ('calypso_mrm_qrm_pao_check_livetrades') STORED,
    PRIMARY KEY (version, row_no),
    FOREIGN KEY (source_table, version) REFERENCES source_release
);

CREATE TABLE IF NOT EXISTS calypso_riskmeasure (
    version INTEGER NOT NULL, row_no INTEGER NOT NULL, synthetic_flag INTEGER NOT NULL CHECK (synthetic_flag IN (0, 1)),
    raw_row TEXT NOT NULL,
    "report" TEXT,
    "oper_date" TEXT,
    source_table TEXT GENERATED ALWAYS AS ('calypso_riskmeasure') STORED,
    PRIMARY KEY (version, row_no),
    FOREIGN KEY (source_table, version) REFERENCES source_release
);

CREATE TABLE IF NOT EXISTS calypso_riskmeasureelement (
    version INTEGER NOT NULL, row_no INTEGER NOT NULL, synthetic_flag INTEGER NOT NULL CHECK (synthetic_flag IN (0, 1)),
    raw_row TEXT NOT NULL,
    "id" TEXT,
    "oper_date" TEXT,
    source_table TEXT GENERATED ALWAYS AS ('calypso_riskmeasureelement') STORED,
    PRIMARY KEY (version, row_no),
    FOREIGN KEY (source_table, version) REFERENCES source_release
);

CREATE TABLE IF NOT EXISTS calypso_pao_mortage_amortization (
    version INTEGER NOT NULL, row_no INTEGER NOT NULL, synthetic_flag INTEGER NOT NULL CHECK (synthetic_flag IN (0, 1)),
    raw_row TEXT NOT NULL,
    "value_date" TEXT,
    source_table TEXT GENERATED ALWAYS AS ('calypso_pao_mortage_amortization') STORED,
    PRIMARY KEY (version, row_no),
    FOREIGN KEY (source_table, version) REFERENCES source_release
);

CREATE TABLE IF NOT EXISTS calypso_marketdataexportreport_vtb_allcurvesquotes (
    version INTEGER NOT NULL, row_no INTEGER NOT NULL, synthetic_flag INTEGER NOT NULL CHECK (synthetic_flag IN (0, 1)),
    raw_row TEXT NOT NULL,
    "value_date" TEXT,
    source_table TEXT GENERATED ALWAYS AS ('calypso_marketdataexportreport_vtb_allcurvesquotes') STORED,
    PRIMARY KEY (version, row_no),
    FOREIGN KEY (source_table, version) REFERENCES source_release
);

CREATE TABLE IF NOT EXISTS calypso_vtb_securities_positions (
    version INTEGER NOT NULL, row_no INTEGER NOT NULL, synthetic_flag INTEGER NOT NULL CHECK (synthetic_flag IN (0, 1)),
    raw_row TEXT NOT NULL,
    "value_date" TEXT,
    source_table TEXT GENERATED ALWAYS AS ('calypso_vtb_securities_positions') STORED,
    PRIMARY KEY (version, row_no),
    FOREIGN KEY (source_table, version) REFERENCES source_release
);

CREATE TABLE IF NOT EXISTS cbonds_trading_grounds (
    version INTEGER NOT NULL, row_no INTEGER NOT NULL, synthetic_flag INTEGER NOT NULL CHECK (synthetic_flag IN (0, 1)),
    raw_row TEXT NOT NULL,
    "id" TEXT,
    "operdate" TEXT,
    source_table TEXT GENERATED ALWAYS AS ('cbonds_trading_grounds') STORED,
    PRIMARY KEY (version, row_no),
    FOREIGN KEY (source_table, version) REFERENCES source_release
);
