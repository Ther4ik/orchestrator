-- Включение поддержки внешних ключей в SQLite
PRAGMA foreign_keys = ON;
-- process_run (Запуск бизнес-процесса)
CREATE TABLE IF NOT EXISTS process_run (
    run_id TEXT PRIMARY KEY,             -- Уникальный ID запуска 
    scenario INTEGER NOT NULL,           -- Номер сценария (1 или 2)
    business_date TEXT NOT NULL,         -- Бизнес-дата расчёта 
    status TEXT NOT NULL DEFAULT 'pending', -- Статус: pending, running, succeeded, failed
    started_at TEXT,                     -- Время начала (YYYY-MM-DD HH:MM:SS)
    finished_at TEXT,                    -- Время окончания
    created_at TEXT NOT NULL DEFAULT (datetime('now')) -- Время создания записи
);
-- process_step (Шаг внутри запуска)
CREATE TABLE IF NOT EXISTS process_step (
    step_id TEXT PRIMARY KEY,            -- Уникальный ID шага
    run_id TEXT NOT NULL,                -- Ссылка на запуск
    step_name TEXT NOT NULL,             -- Имя шага (load, validate, calculate, write)
    step_order INTEGER NOT NULL,         -- Порядок выполнения 
    status TEXT NOT NULL DEFAULT 'pending',
    started_at TEXT,
    finished_at TEXT,
    -- Внешний ключ: если удалим запуск, удалятся и все его шаги
    FOREIGN KEY (run_id) REFERENCES process_run(run_id) ON DELETE CASCADE
);
-- step_log (Логи событий внутри шага)
CREATE TABLE IF NOT EXISTS step_log (
    log_id INTEGER PRIMARY KEY AUTOINCREMENT, -- Автоматический номер 
    step_id TEXT NOT NULL,               -- Ссылка на шаг 
    timestamp TEXT NOT NULL DEFAULT (datetime('now')), -- Время события
    level TEXT NOT NULL DEFAULT 'INFO',  -- Уровень: INFO, WARN, ERROR
    message TEXT NOT NULL,               -- Текст сообщения
    -- Внешний ключ: если удалим шаг, удалятся и его логи
    FOREIGN KEY (step_id) REFERENCES process_step(step_id) ON DELETE CASCADE
);
-- ИНДЕКСЫ (Ускоряют поиск для дашборда)
CREATE INDEX IF NOT EXISTS idx_step_run_id ON process_step(run_id);
CREATE INDEX IF NOT EXISTS idx_log_step_id ON step_log(step_id);
CREATE INDEX IF NOT EXISTS idx_run_status ON process_run(status);