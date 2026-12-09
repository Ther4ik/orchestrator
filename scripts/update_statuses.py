"""
Скрипт автоматического обновления статусов процессов по логам шагов.
"""

import sqlite3
from datetime import datetime

DB_PATH = r'C:\project\orchestrator\db\garaz_risk.db'


def update_step_statuses(conn):
    """Обновляет статусы шагов на основе их логов."""
    cursor = conn.cursor()
    
    # Получаем все шаги
    cursor.execute("SELECT step_id, started_at, finished_at FROM process_step")
    steps = cursor.fetchall()
    
    updated = 0
    for step_id, started_at, finished_at in steps:
        # Считаем логи по уровням
        cursor.execute("""
            SELECT level, COUNT(*) 
            FROM step_log 
            WHERE step_id = ?
            GROUP BY level
        """, (step_id,))
        logs = {row[0]: row[1] for row in cursor.fetchall()}
        
        # Определяем новый статус
        if logs.get('ERROR', 0) > 0:
            new_status = 'failed'
        elif logs.get('WARN', 0) > 0:
            new_status = 'completed_with_warnings'
        elif finished_at is not None:
            new_status = 'succeeded'
        elif started_at is not None:
            new_status = 'running'
        else:
            new_status = 'pending'
        
        # Проверяем текущий статус
        cursor.execute("SELECT status FROM process_step WHERE step_id = ?", (step_id,))
        current_status = cursor.fetchone()[0]
        
        # Обновляем, если изменился
        if current_status != new_status:
            cursor.execute("""
                UPDATE process_step 
                SET status = ? 
                WHERE step_id = ?
            """, (new_status, step_id))
            updated += 1
    
    return updated


def update_run_statuses(conn):
    """Обновляет статусы запусков на основе их шагов."""
    cursor = conn.cursor()
    
    # Получаем все запуски
    cursor.execute("SELECT run_id FROM process_run")
    runs = cursor.fetchall()
    
    updated = 0
    for (run_id,) in runs:
        # Считаем шаги по статусам
        cursor.execute("""
            SELECT status, COUNT(*) 
            FROM process_step 
            WHERE run_id = ?
            GROUP BY status
        """, (run_id,))
        step_counts = {row[0]: row[1] for row in cursor.fetchall()}
        
        total_steps = sum(step_counts.values())
        
        # Определяем новый статус
        if step_counts.get('failed', 0) > 0:
            new_status = 'failed'
        elif step_counts.get('running', 0) > 0:
            new_status = 'running'
        elif step_counts.get('succeeded', 0) == total_steps and total_steps > 0:
            new_status = 'succeeded'
        else:
            new_status = 'pending'
        
        # Проверяем текущий статус
        cursor.execute("SELECT status FROM process_run WHERE run_id = ?", (run_id,))
        current_status = cursor.fetchone()[0]
        
        # Обновляем, если изменился
        if current_status != new_status:
            cursor.execute("""
                UPDATE process_run 
                SET status = ? 
                WHERE run_id = ?
            """, (new_status, run_id))
            updated += 1
    
    return updated


def main():
    conn = sqlite3.connect(DB_PATH)
    
    print(f"Обновление статусов: {datetime.now()}")
    print("=" * 60)
    
    # Обновляем статусы шагов
    steps_updated = update_step_statuses(conn)
    print(f"Обновлено статусов шагов: {steps_updated}")
    
    # Обновляем статусы запусков
    runs_updated = update_run_statuses(conn)
    print(f"Обновлено статусов запусков: {runs_updated}")
    
    conn.commit()
    conn.close()
    
    print("=" * 60)
    print("Обновление завершено")


if __name__ == "__main__":
    main()