-- автоматическое обноввление статусов по логам шагов
-- SQL-представления (читают статусы на лету)
-- Представление: статус каждого шага на основе его логов
CREATE VIEW IF NOT EXISTS v_step_status AS
SELECT 
    s.step_id,
    s.run_id,
    s.step_name,
    s.step_order,
    s.started_at,
    s.finished_at,
    -- Определяем статус по логам
    CASE
        WHEN EXISTS (
            SELECT 1 FROM step_log l 
            WHERE l.step_id = s.step_id AND l.level = 'ERROR'
        ) THEN 'failed'
        WHEN EXISTS (
            SELECT 1 FROM step_log l 
            WHERE l.step_id = s.step_id AND l.level = 'WARN'
        ) THEN 'completed_with_warnings'
        WHEN s.finished_at IS NOT NULL THEN 'succeeded'
        WHEN s.started_at IS NOT NULL THEN 'running'
        ELSE 'pending'
    END AS computed_status,
    -- Количество логов по уровням
    (SELECT COUNT(*) FROM step_log l WHERE l.step_id = s.step_id) AS log_count,
    (SELECT COUNT(*) FROM step_log l WHERE l.step_id = s.step_id AND l.level = 'ERROR') AS error_count,
    (SELECT COUNT(*) FROM step_log l WHERE l.step_id = s.step_id AND l.level = 'WARN') AS warn_count,
    (SELECT COUNT(*) FROM step_log l WHERE l.step_id = s.step_id AND l.level = 'INFO') AS info_count
FROM process_step s;


-- Представление: статус каждого запуска на основе его шагов
CREATE VIEW IF NOT EXISTS v_run_status AS
SELECT 
    r.run_id,
    r.scenario,
    r.business_date,
    r.started_at,
    r.finished_at,
    -- Статус запуска = агрегат статусов шагов
    CASE
        WHEN EXISTS (
            SELECT 1 FROM process_step s 
            WHERE s.run_id = r.run_id AND s.status = 'failed'
        ) THEN 'failed'
        WHEN EXISTS (
            SELECT 1 FROM process_step s 
            WHERE s.run_id = r.run_id AND s.status = 'running'
        ) THEN 'running'
        WHEN (
            SELECT COUNT(*) FROM process_step s 
            WHERE s.run_id = r.run_id AND s.status = 'succeeded'
        ) = (
            SELECT COUNT(*) FROM process_step s 
            WHERE s.run_id = r.run_id
        ) AND (
            SELECT COUNT(*) FROM process_step s 
            WHERE s.run_id = r.run_id
        ) > 0 THEN 'succeeded'
        ELSE 'pending'
    END AS computed_status,
    -- Метрики
    (SELECT COUNT(*) FROM process_step s WHERE s.run_id = r.run_id) AS total_steps,
    (SELECT COUNT(*) FROM process_step s WHERE s.run_id = r.run_id AND s.status = 'succeeded') AS succeeded_steps,
    (SELECT COUNT(*) FROM process_step s WHERE s.run_id = r.run_id AND s.status = 'failed') AS failed_steps,
    (SELECT COUNT(*) FROM process_step s WHERE s.run_id = r.run_id AND s.status = 'running') AS running_steps
FROM process_run r;