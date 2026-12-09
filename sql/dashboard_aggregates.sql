-- агрегаты для дашборда
-- 1. Длительность каждого шага (в секундах)
CREATE VIEW IF NOT EXISTS v_step_duration AS
SELECT 
    s.step_id,
    s.run_id,
    s.step_name,
    s.step_order,
    s.status,
    s.started_at,
    s.finished_at,
    -- Вычисляем длительность в секундах
    CASE
        WHEN s.started_at IS NOT NULL AND s.finished_at IS NOT NULL THEN
            CAST((julianday(s.finished_at) - julianday(s.started_at)) * 86400 AS INTEGER)
        WHEN s.started_at IS NOT NULL THEN
            CAST((julianday('now') - julianday(s.started_at)) * 86400 AS INTEGER)
        ELSE 0
    END AS duration_seconds
FROM process_step s;
-- 2. Общая длительность запуска
CREATE VIEW IF NOT EXISTS v_run_duration AS
SELECT 
    r.run_id,
    r.scenario,
    r.business_date,
    r.status,
    r.started_at,
    r.finished_at,
    -- Длительность запуска
    CASE
        WHEN r.started_at IS NOT NULL AND r.finished_at IS NOT NULL THEN
            CAST((julianday(r.finished_at) - julianday(r.started_at)) * 86400 AS INTEGER)
        WHEN r.started_at IS NOT NULL THEN
            CAST((julianday('now') - julianday(r.started_at)) * 86400 AS INTEGER)
        ELSE 0
    END AS total_duration_seconds,
    -- Количество шагов
    (SELECT COUNT(*) FROM process_step s WHERE s.run_id = r.run_id) AS total_steps,
    -- Успешных шагов
    (SELECT COUNT(*) FROM process_step s WHERE s.run_id = r.run_id AND s.status = 'succeeded') AS succeeded_steps,
    -- Проваленных шагов
    (SELECT COUNT(*) FROM process_step s WHERE s.run_id = r.run_id AND s.status = 'failed') AS failed_steps
FROM process_run r;
-- 3. Самый медленный шаг по каждому запуску
CREATE VIEW IF NOT EXISTS v_slowest_step AS
SELECT 
    sd.run_id,
    sd.step_id,
    sd.step_name,
    sd.duration_seconds,
    r.scenario,
    r.business_date
FROM v_step_duration sd
JOIN process_run r ON sd.run_id = r.run_id
WHERE sd.duration_seconds = (
    SELECT MAX(sd2.duration_seconds)
    FROM v_step_duration sd2
    WHERE sd2.run_id = sd.run_id
);
-- 4. Статистика по всем запускам (для сводки на дашборде)
CREATE VIEW IF NOT EXISTS v_run_statistics AS
SELECT 
    COUNT(*) AS total_runs,
    SUM(CASE WHEN status = 'succeeded' THEN 1 ELSE 0 END) AS succeeded_runs,
    SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed_runs,
    SUM(CASE WHEN status = 'running' THEN 1 ELSE 0 END) AS running_runs,
    SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) AS pending_runs,
    AVG(
        CASE
            WHEN started_at IS NOT NULL AND finished_at IS NOT NULL THEN
                (julianday(finished_at) - julianday(started_at)) * 86400
        END
    ) AS avg_duration_seconds,
    MAX(
        CASE
            WHEN started_at IS NOT NULL AND finished_at IS NOT NULL THEN
                (julianday(finished_at) - julianday(started_at)) * 86400
        END
    ) AS max_duration_seconds,
    MIN(
        CASE
            WHEN started_at IS NOT NULL AND finished_at IS NOT NULL THEN
                (julianday(finished_at) - julianday(started_at)) * 86400
        END
    ) AS min_duration_seconds
FROM process_run;
-- 5. Топ-10 самых медленных шагов (для анализа узких мест)
CREATE VIEW IF NOT EXISTS v_top_slowest_steps AS
SELECT 
    sd.step_name,
    sd.duration_seconds,
    sd.run_id,
    r.scenario,
    r.business_date,
    r.status AS run_status
FROM v_step_duration sd
JOIN process_run r ON sd.run_id = r.run_id
ORDER BY sd.duration_seconds DESC
LIMIT 10;
-- 6. Распределение шагов по статусам (для круговой диаграммы)
CREATE VIEW IF NOT EXISTS v_step_status_distribution AS
SELECT 
    status,
    COUNT(*) AS count,
    ROUND(COUNT(*) * 100.0 / (SELECT COUNT(*) FROM process_step), 2) AS percentage
FROM process_step
GROUP BY status;