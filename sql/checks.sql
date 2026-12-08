-- Статусы формирует триггер apply_step_log из schema.sql.
SELECT * FROM run_durations ORDER BY seq DESC;
SELECT * FROM step_durations ORDER BY run_id, step_no;
SELECT * FROM slowest_step;
SELECT r.run_id, r.status, a.im_total, a.stress_total, b.risk_value
FROM process_run r LEFT JOIN result_a_summary a USING(run_id) LEFT JOIN result_b_summary b USING(run_id)
ORDER BY r.seq DESC;
-- После завершения здесь должно быть ноль строк.
SELECT s.* FROM staging s JOIN process_run r USING(run_id) WHERE r.finished_at IS NOT NULL;
SELECT g.* FROM resource_registry g JOIN process_run r USING(run_id)
WHERE r.finished_at IS NOT NULL AND g.released_at IS NULL;

