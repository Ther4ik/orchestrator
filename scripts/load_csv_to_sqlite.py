"""
Скрипт загрузки CSV в SQLite.
Автоматически определяет колонки и типы, создаёт таблицы, загружает данные.
Добавляет технические поля для оркестрации.
"""
import csv
import sqlite3
import os
import re
from datetime import datetime

DB_PATH = r'C:\project\orchestrator\db\garaz_risk.db'
DATA_DIR = r'C:\project\orchestrator\data'

# Маппинг: имя файла -> имя таблицы в БД (без суффикса даты)
CSV_TO_TABLE = {
    'calypso_live_trades.csv': 'calypso_live_trades',
    'calypso_marketdataexportreport_vtb_allcurvesquotes2_202610271235.csv': 'calypso_marketdataexportreport_vtb_allcurvesquotes2',
    'calypso_mrm_qrm_pao_check_livetrades_202610271404.csv': 'calypso_mrm_qrm_pao_check_livetrades',
    'calypso_pao_mortage_amortization_202610271034.csv': 'calypso_pao_mortage_amortization',
    'calypso_repo_trades_202610271218.csv': 'calypso_repo_trades',
    'calypso_riskmeasure_0918_202610271108.csv': 'calypso_riskmeasure_0918',
    'calypso_riskmeasureelement_0918_202610271120.csv': 'calypso_riskmeasureelement_0918',
    'calypso_rmdataitems_0918_202610271214.csv': 'calypso_rmdataitems_0918',
    'calypso_trade_202610271349.csv': 'calypso_trade',
    'calypso_vtb_securities_positions_202610271244.csv': 'calypso_vtb_securities_positions',
    'cbonds_trading_grounds_202610221707.csv': 'cbonds_trading_grounds',
    'cbonds_tradings_stocks_202610221644.csv': 'cbonds_tradings_stocks',
    'rudata_ratingshistory_202610271258.csv': 'rudata_ratingshistory',
}

ALWAYS_TEXT_COLUMNS = {
    'id', 'trade_id', 'isin', 'currency', 'cur_code', 'account',
    'accountnumber', 'instr_short', 'short_isin', 'place_id',
    'emission_id', 'trading_ground_id', 'rating_id', 'object_id',
    'elementid', 'riskmeasureelementid', 'reportref', 'calypso_id',
    'position_id', 'dealnumber', 'mic', 'country', 'name', 'source',
    'quotetype', 'status', 'book', 'product_type', 'counterparty',
    'trade_status', 'rating', 'agency', 'scale', 'rating_object_type',
    'factor', 'report', 'oper_date', 'ingestion_id', 'source_file_sha256',
    'batch_ref', 'rep_part_num', 'external_reference', 'csa_id',
    'product_subtype', 'product_extendedtype', 'product_description',
    'product_id', 'productfamily', 'productcurrency', 'productcodeisin',
    'productcodeindustrygroup', 'productcodesecuritytype',
    'counterparty_shortname', 'counterpartyfullname',
    'counterparty_short_name', 'counterparty_attribute_inn',
    'counterparty_attribute_siebel_code', 'counterparty_attribute_ogress_code',
    'issuer', 'issuerlongname', 'issuer_attr_inn', 'issuer_attr_siebel_code',
    'issuer_attr_ogress_code', 'issuer_full_name',
    'processing_org_short_name', 'processing_org_full_name',
    'underlying_security', 'underlying_security_name',
    'underlying_product_code_isin', 'underlying_product_type',
    'underlying_security_currency', 'trade_currency', 'settle_cur',
    'strike_currency', 'prim_cur', 'sec_cur', 'currency_pair',
    'currency_id', 'currency_name', 'currency_name_rus',
    'csaeligiblecurrencies', 'csacollateralpolicy',
    'contractleexternalref', 'contracttype', 'contractlefullname',
    'book_legal_entity', 'mirror_book', 'trader',
    'trade_keyword_sourcesystemid', 'vtb_pricername',
    'product_code_isin', 'product_code_bb_unique',
    'quote_name', 'bundlename', 'security_name',
    'micex_marketprice3', 'agreement_number',
    'place_full_name_eng', 'place_full_name_rus',
    'place_name_eng', 'place_name_rus',
    'emitent_full_name_eng', 'emitent_full_name_rus',
    'emitent_name_eng', 'emitent_name_rus', 'emitent_id',
    'country_name_eng', 'country_name_rus',
    'full_name_eng', 'full_name_rus',
    'name_eng', 'name_rus', 'info_eng', 'info_rus',
    'operating_mic', 'region', 'subregion', 'web_site_url',
    'row_hash', 'acronym', 'trading_grounds_kinds_id',
    'trading_sessions_kinds_id', 'partition_val',
    'rating_agency', 'rating_code', 'rating_full_name_rus',
    'rating_official_name', 'rating_term', 'scale_cur', 'scale_type',
    'sector', 'short_name_issue', 'short_name_org',
    'full_name_org', 'inn', 'lei', 'role', 'rn',
    'fininstid', 'fintoolid', 'load_date',
    'riskmeasure', 'riskmeasureccy', 'rmunderlying',
    'riskmeasurex', 'riskmeasurez', 'rmmktdata', 'isstaticattr',
    'advanced', 'change', 'counter', 'forecast', 'is_accred_br',
    'is_archive', 'is_credit_rating', 'is_sf', 'isregion',
    'last', 'prev', 'last_dt', 'prev_dt',
    'repo_reverse', 'repo_rate_index', 'counterparty',
    'amortizing_structure', 'contract_exchange', 'contract_name',
    'vtb_bond_coupon_type', 'vtb_bond_nearest_offer_type',
    'vtb_underlying_quotetype', 'coupon_type',
    'issuecreditratingfitch', 'issuecreditratingsnp',
    'issuecreditratingmoody', 'issuercreditratingsp',
    'vtbunderlyingcountry', 'vtbunderlyingcountryofrisk',
    'vtb_commodityswap2_reset_name', 'vtb_creditdefaultswap_frequency',
    'rate_index_1', 'pay_leg_type', 'rcv_leg_type',
    'pay_leg_principal_ccy', 'rcv_leg_principal_ccy',
    'pay_leg_rate_index_spread_part', 'rcv_leg_rate_index_spread_part',
    'vtb_pay_leg_amortisation', 'vtb_rec_leg_amortisation',
    'vtb_mdi_usage_dis', 'vtb_mdi_usage_for',
    'vtb_mdi_usage_prob', 'vtb_mdi_usage_vol',
    'vtb_cb_assets', 'vtb_cb_liabilities',
    'itemtype',
}


def sanitize_column_name(name):
    return name.strip().strip('"').strip("'").strip()


def detect_column_type(values):
    has_int = False
    has_float = False
    has_text = False
    
    for val in values[:200]:  # Проверяем первые 200 значений
        if val is None or val.strip() == '' or val.strip() == 'None':
            continue
        
        val = val.strip()
        
        try:
            int(val)
            has_int = True
            continue
        except ValueError:
            pass
        
        try:
            float(val.replace(',', '.'))
            has_float = True
            continue
        except ValueError:
            pass
        
        has_text = True
    
    if has_text:
        return 'TEXT'
    elif has_float:
        return 'NUMERIC'
    elif has_int:
        return 'INTEGER'
    else:
        return 'TEXT'


def load_csv_to_sqlite(csv_path, table_name, conn):
    print(f"\n{'='*70}")
    print(f"Файл:    {os.path.basename(csv_path)}")
    print(f"Таблица: {table_name}")
    print(f"{'='*70}")
    
    # 1. Читаем CSV
    with open(csv_path, 'r', encoding='utf-8-sig') as f:
        reader = csv.reader(f, delimiter=';', quotechar='"')
        headers_raw = next(reader)
        rows = list(reader)
    
    # 2. Очищаем имена колонок
    headers = [sanitize_column_name(h) for h in headers_raw]
    print(f"Колонок: {len(headers)}")
    print(f"Строк:   {len(rows)}")
    
    # 3. Определяем типы
    column_types = {}
    for i, header in enumerate(headers):
        col_lower = header.lower()
        values = [row[i] if i < len(row) else '' for row in rows]
        
        if col_lower in ALWAYS_TEXT_COLUMNS:
            column_types[header] = 'TEXT'
        else:
            column_types[header] = detect_column_type(values)
    
    # 4. Удаляем старую таблицу (если есть)
    conn.execute(f'DROP TABLE IF EXISTS "{table_name}"')
    
    # 5. Формируем CREATE TABLE
    columns_def = []
    for header in headers:
        col_type = column_types[header]
        columns_def.append(f'"{header}" {col_type}')
    
    # Технические поля оркестрации
    columns_def.append('"ingestion_id" TEXT')
    columns_def.append('"source_file_sha256" TEXT')
    columns_def.append('"loaded_at" TEXT DEFAULT (datetime(\'now\'))')
    columns_def.append('"as_of_date" TEXT')
    columns_def.append('"source_filename" TEXT')
    
    create_sql = f'CREATE TABLE "{table_name}" (\n    ' + ',\n    '.join(columns_def) + '\n)'
    conn.execute(create_sql)
    conn.commit()
    print("Таблица создана")
    
    # 6. Показываем типы (первые 10 колонок для примера)
    print(f"\nПример типов колонок:")
    for i, header in enumerate(headers[:10]):
        print(f"  {header:40s} → {column_types[header]}")
    if len(headers) > 10:
        print(f"  ... и ещё {len(headers) - 10} колонок")
    
    # 7. Подготовка данных для вставки
    all_columns = headers + ['ingestion_id', 'source_file_sha256', 'loaded_at', 'as_of_date', 'source_filename']
    placeholders = ', '.join(['?' for _ in all_columns])
    columns_str = ', '.join([f'"{c}"' for c in all_columns])
    insert_sql = f'INSERT INTO "{table_name}" ({columns_str}) VALUES ({placeholders})'
    
    # 8. Формируем данные
    data_to_insert = []
    ingestion_id = f'ing-{os.path.basename(csv_path)}'
    for row in rows:
        # Дополняем пустыми, если строка короче заголовков
        while len(row) < len(headers):
            row.append('')
        row = row[:len(headers)]
        # Добавляем технические поля
        row = row + [ingestion_id, '', '', '', os.path.basename(csv_path)]
        data_to_insert.append(row)
    
    # 9. Вставляем пакетами
    batch_size = 1000
    for i in range(0, len(data_to_insert), batch_size):
        batch = data_to_insert[i:i+batch_size]
        conn.executemany(insert_sql, batch)
        conn.commit()
        print(f"  Загружено: {min(i+batch_size, len(data_to_insert))} / {len(data_to_insert)}")
    
    print(f"Загрузка завершена: {len(rows)} строк")


def main():
    if not os.path.exists(DB_PATH):
        print(f"База данных не найдена: {DB_PATH}")
        print("Сначала создай её через DB Browser for SQLite")
        return
    
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    
    print(f"База данных: {DB_PATH}")
    print(f"Папка с данными: {DATA_DIR}")
    
    total_loaded = 0
    for csv_file, table_name in CSV_TO_TABLE.items():
        csv_path = os.path.join(DATA_DIR, csv_file)
        
        if not os.path.exists(csv_path):
            print(f"Файл не найден: {csv_file}")
            continue
        
        try:
            load_csv_to_sqlite(csv_path, table_name, conn)
            total_loaded += 1
        except Exception as e:
            print(f"Ошибка при загрузке {csv_file}: {e}")
            import traceback
            traceback.print_exc()
    
    conn.close()
    print(f"\n{'='*70}")
    print(f"Завершено: {total_loaded} / {len(CSV_TO_TABLE)} файлов загружено")


if __name__ == '__main__':
    main()