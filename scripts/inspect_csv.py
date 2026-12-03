
import csv
import os

DATA_DIR = r'C:\project\orchestrator\data'

# Список CSV-файлов для проверки
CSV_FILES = [
    'calypso_live_trades.csv',
    'calypso_marketdataexportreport_vtb_allcurvesquotes2_202610271235.csv',
    'calypso_mrm_qrm_pao_check_livetrades_202610271404.csv',
    'calypso_pao_mortage_amortization_202610271034.csv',
    'calypso_repo_trades_202610271218.csv',
    'calypso_riskmeasure_0918_202610271108.csv',
    'calypso_riskmeasureelement_0918_202610271120.csv',
    'calypso_rmdataitems_0918_202610271214.csv',
    'calypso_trade_202610271349.csv',
    'calypso_vtb_securities_positions_202610271244.csv',
    'cbonds_trading_grounds_202610221707.csv',
    'cbonds_tradings_stocks_202610221644.csv',
    'rudata_ratingshistory_202610271258.csv',
]


def inspect_csv(csv_path):
    """Показать заголовки и количество строк в CSV."""
    print(f"\n{'='*70}")
    print(f"Файл: {os.path.basename(csv_path)}")
    print(f"{'='*70}")
    
    with open(csv_path, 'r', encoding='utf-8-sig') as f:
        # Читаем первую строку — это заголовки
        first_line = f.readline()
        # Разделяем по ;;
        headers = first_line.strip().split(';')
        
        # Считаем остальные строки (данные)
        row_count = sum(1 for _ in f)
    
    print(f"Колонок: {len(headers)}")
    print(f"Строк данных: {row_count}")
    print(f"\nСписок колонок:")
    for i, h in enumerate(headers, 1):
        print(f"  {i:3d}. {h}")


def main():
    print(f"Папка с данными: {DATA_DIR}\n")
    
    for csv_file in CSV_FILES:
        csv_path = os.path.join(DATA_DIR, csv_file)
        
        if not os.path.exists(csv_path):
            print(f"Файл не найден: {csv_file}")
            continue
        
        inspect_csv(csv_path)
    
    print(f"\n{'='*70}")
    print("Проверка завершена")


if __name__ == '__main__':
    main()