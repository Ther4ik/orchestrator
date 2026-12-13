"use strict";

const $ = (id) => document.getElementById(id);
const esc = (value) => String(value ?? "—").replace(/[&<>"']/g, (char) =>
  ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"}[char]));
const shapes = {
  grid: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
  play: '<path d="M7 4.5 20 12 7 19.5z"/>',
  database: '<ellipse cx="12" cy="5.5" rx="8" ry="3"/><path d="M4 5.5v13c0 1.7 3.6 3 8 3s8-1.3 8-3v-13M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
  file: '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M8.5 8h7M8.5 12h7M8.5 16h4"/>',
  layers: '<path d="M2.5 7.5 12 2.8l9.5 4.7L12 12.2zM3 12l9 4.6 9-4.6M3 16.4l9 4.6 9-4.6"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2.5"/>',
  bolt: '<path d="M13.5 2.8 5 13h6l-.5 8.2L19 10.5h-6z"/>',
  chart: '<path d="M5 19v-5m5 5V9m5 10V5m5 14v-8" stroke-width="2.75"/>',
};
const icon = (name) => '<svg class="icon" aria-hidden="true" viewBox="0 0 24 24">' + shapes[name] + '</svg>';
document.querySelectorAll("[data-icon]").forEach((el) => { el.innerHTML = icon(el.dataset.icon); });

const views = 
{
  monitor: ["Мониторинг","Состояние системы, очередь и текущие задачи"],
  launch: ["Запуск расчёта",""],
  sources: ["Источники данных",""],
  results: ["Результаты и журнал",""],
};

const status = 
{
  queued: ["В очереди","warn"], running: ["Выполняется","good"], success: ["Успех","good"],
  failed: ["Ошибка","bad"], cancelled: ["Отменено",""], rejected: ["Отклонено","bad"], pending: ["Ожидает",""],
};
const decisions = {run:"Запущен", queue:"В очереди", reject:"Отклонён", failed:"Ошибка", retry:"Повтор"};
const stepNames = {load:"Загрузка", layout:"Раскладка", calculate:"Расчёт", write_staging:"Черновая запись", publish:"Публикация"};
const riskStatuses = {OK:["ОК","good"], FORCE_CLOSE:["Принудительное закрытие","bad"], MARGIN_CALL:["Маржин-колл","bad"], STRESS_WARNING:["Стресс-предупреждение","warn"]};
const fundsNames = {matched:"По счёту",prefix:"По префиксу",synthetic:"Синтетика"};
const pages = {};

let timer, busy = false;

function schedule() 
{
  clearTimeout(timer);
  if (document.hidden) return;
  timer = setTimeout(refresh, busy ? 1000 : 10000);
}

const processes = {};
let view = "", filter = "", selected = "", launched = "", published = "", offset = 0;
let revision = 0, refreshing = false, rendered = false, serviceOnline = false, feedbackTimer;
let requestInfo = null;

const dateFormat = new Intl.DateTimeFormat("ru-RU", {dateStyle:"short", timeStyle:"medium"});
const clockFormat = new Intl.DateTimeFormat("ru-RU", {timeStyle:"medium"});
const numFormat = new Intl.NumberFormat("ru-RU", {maximumFractionDigits:2});

function date(value, onlyTime = false) {
  return value ? (onlyTime ? clockFormat : dateFormat).format(new Date(value)) : "—";
}
function numeric(value) {
  return value == null ? "—" : numFormat.format(value);
}
function seconds(value) {
  return value == null ? "—" : numeric(value) + " с";
}
function pill(label, tone = "") {
  return '<span class="pill ' + tone + '">' + esc(label) + '</span>';
}
function statusPill(value) {
  return pill(...(status[value] ?? [value]));
}
function runLink(runId) {
  if (!runId) return "—";
  return '<button class="text-button mono" data-run="' + esc(runId) + '" title="' + esc(runId) + '">' + esc(runId.slice(0,8)) + '</button>';
}
function table(headers, rows, empty) {
  if (!rows.length) return '<div class="empty">' + esc(empty) + '</div>';
  return '<div class="table-frame"><table><thead><tr>' + headers.map((cell) => '<th scope="col">' + esc(cell) + '</th>').join("") +
    '</tr></thead><tbody>' + rows.map((row) => '<tr>' + row.map((cell) => '<td>' + cell + '</td>').join("") + '</tr>').join("") + '</tbody></table></div>';
}
function listPage(key, rows, size = 5) 
{
  const count = Math.ceil(rows.length / size);
  const page = pages[key] = Math.min(pages[key] || 0, Math.max(0,count-1));
  $(key + "-page").innerHTML = count > 1 ? '<div class="pages"><button aria-label="Предыдущая страница" data-page="' + key +
    '" data-shift="-1" ' + (page ? "" : "disabled") + '>‹</button><span>' + (page + 1) + ' / ' + count +
    '</span><button aria-label="Следующая страница" data-page="' + key + '" data-shift="1" ' +
    (page + 1 < count ? "" : "disabled") + '>›</button></div>' : "";
  return rows.slice(page * size, (page + 1) * size);
}

async function api(path, body) {
  const response = await fetch("/api" + path, {
    ...(body === undefined ? {} : {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)}),
    signal: AbortSignal.timeout(6000),
  });
  const result = await response.json();
  if (!response.ok) {
    const message = Array.isArray(result.detail) ? result.detail.map((item) => item.msg).join(". ") : result.detail;
    throw new Error(message || "Сервер вернул ошибку");
  }
  return result;
}
function notify(text, error = false) {
  clearTimeout(feedbackTimer);
  const box = $("feedback");
  box.textContent = text;
  box.classList.toggle("error", error);
  box.hidden = false;
  feedbackTimer = setTimeout(() => { box.hidden = true; }, error ? 10000 : 4500);
}

function showView() {
  const route = location.hash.slice(1);
  view = Object.hasOwn(views, route) ? route : "monitor";
  document.querySelectorAll(".view").forEach((section) => { section.hidden = section.id !== view; });
  document.querySelectorAll("[data-view]").forEach((link) => {
    if (link.dataset.view === view) link.setAttribute("aria-current","page");
    else link.removeAttribute("aria-current");
  });
  $("page-title").textContent = views[view][0];
  $("page-description").textContent = views[view][1];
  $("page-description").hidden = !views[view][1];
  // У двух экранов с несколькими секциями заголовки находятся внутри карточек.
  $("page-title").classList.toggle("visually-hidden", view === "launch" || view === "sources");
  revision++;
  rendered = false;
  refresh();
}
function updateHealth(health) {
  serviceOnline = Boolean(health?.ok);
  $("health").className = "health " + (serviceOnline ? "" : "failure");
  $("health").lastElementChild.textContent = serviceOnline ? "Связь с сервером" : "Нет связи";
  $("fixture-flag").hidden = health?.dataset !== "fixture";
}
function label(process) {
  return processes[process]?.title ?? process;
}

function overview() {
  const statusText = serviceOnline ? "Работает" : "Нет связи";
  return '<span class="state-dot ' + (serviceOnline ? "" : "failure") + '"></span>' + statusText;
}
function renderMonitor(queue, runs, conflicts, detail) {
  const cards = [["layers","Состояние системы",overview()],
                 ["play","Активные задачи",esc(queue.load) + ' <small> / ' + esc(queue.quota) + ' квота</small>'],
                 ["database","Ресурсы",esc(queue.resources) + ' <small>занято</small>'],
                 ["bolt","Конфликты",esc(queue.conflicts)]];
  $("monitor-metrics").innerHTML = cards.map(([name,title,value], index) => '<div class="metric"><div class="metric-head">' +
    '<span class="metric-icon">' + icon(name) + '</span>' + esc(title) + '</div><div class="metric-value ' +
    (index === 0 ? "system" : "") + '">' + value + '</div></div>').join("");
  $("queue-table").innerHTML = table(["Run ID","Процесс","Дата запроса","Ожидает с","Причина"],
    listPage("queue", queue.items).map((row) => [runLink(row.run_id), esc(label(row.process_id)), esc(row.request_date),
      date(row.queued_at,true), reasons(row.wait_reason)]), "Очередь пуста. Ожидающих расчётов нет.");
  $("run-table").innerHTML = table(["Run ID","Процесс","Статус","Дата расчёта","Начало","Время"],
    listPage("runs", runs).map((row) => [runLink(row.run_id), esc(label(row.process_id)), statusPill(row.status),
      esc(row.business_date), date(row.started_at,true), seconds(row.execution_seconds)]), "Запусков пока нет.");
  $("conflict-table").innerHTML = table(["Код","Run ID","Решение","Время","Причина"],
    listPage("conflicts", conflicts).map((row) => [pill(row.conflict_code),runLink(row.run_id),
      esc(decisions[row.decision] || row.decision),date(row.decided_at,true),esc(row.reason)]), "Диспетчер пока не зарегистрировал ни одного конфликта.");
  $("monitor-detail").classList.toggle("unselected", !detail);
  renderDetails("monitor-detail", detail);
}
function reasons(items) {
  return items.length ? items.map((item) => '<div>' + esc(item.code + " " + item.text) + (item.blocked_by ? " " + runLink(item.blocked_by) : "") + '</div>').join("") : "—";
}
function values(items) {
  return "<dl>" + items.map(([name,value]) => '<dt>' + esc(name) + '</dt><dd>' + value + '</dd>').join("") + "</dl>";
}
function renderDetails(targetId, row) {
  const target = $(targetId);
  if (!row) {
    target.innerHTML = '<div class="section-heading"><span class="section-icon">' + icon("play") +
      '</span><h2>Детали задачи</h2></div><div class="empty">Выберите запуск в очереди или таблице задач.</div>';
    return;
  }
  const expanded = new Set([...target.querySelectorAll("details[open]")].map((el) => el.dataset.panel));
  const buttons = [];
  if (["queued","running"].includes(row.status)) buttons.push('<button class="primary" data-action="cancel" data-id="' + esc(row.run_id) + '" ' +
    (row.cancel_requested ? "disabled" : "") + '>' + (row.cancel_requested ? "Запрошена отмена" : "Отменить") + '</button>');
  if (row.status === "failed") buttons.push('<button class="primary" data-action="retry" data-id="' + esc(row.run_id) + '">Повторить</button>');
  if (row.status === "success") buttons.push('<button class="secondary" data-result="' + esc(row.run_id) + '">Открыть результат</button>');
  const step = (item) => '<div class="step"><strong>' + esc(stepNames[item.step_name]) +
    '</strong>' + statusPill(item.status) + '<small>' + date(item.started_at,true) + ' → ' + date(item.finished_at,true) +
    '　' + seconds(item.duration_seconds) + '</small></div>';
  const names = row.versions.map((item) => '<li>' + esc(item.source_table) + ' · ' + (item.version ? "v" + item.version : "нет поставки") + '</li>').join("");
  const conflicts = row.conflicts.map((item) => '<li>' + esc(item.conflict_code + " " + item.reason) + '</li>').join("");
  target.innerHTML = '<div class="section-heading"><span class="section-icon">' + icon("play") +
    '</span><div><h2>' + esc(label(row.process_id)) + '</h2><span class="detail-run-id mono">' + esc(row.run_id) + '</span></div>' +
    (targetId === "monitor-detail" ? '<button class="icon-button section-controls" data-close="monitor" aria-label="Закрыть детали">×</button>' : "") + '</div>' +
    values([["Статус",statusPill(row.status)],["Первичное решение",esc(decisions[row.verdict])],
      ["Дата запроса",esc(row.request_date)],["Дата расчёта",esc(row.business_date)],["Попытка",esc(row.attempt_no)],
      ["Инициатор",esc(row.initiator)],["Тип запуска",row.trigger === "manual" ? "Ручной" : "Автоматический"],
      ["Ожидание / работа",seconds(row.queue_seconds) + " / " + seconds(row.execution_seconds)],
      ...(row.slowest_step ? [["Самый медленный шаг",esc(stepNames[row.slowest_step.step_name]) + " · " + seconds(row.slowest_step.duration_seconds)]] : []),
      ...(row.parent_run_id ? [["Предыдущий запуск",runLink(row.parent_run_id)]] : [])]) +
    (row.error ? '<p class="details-error">' + esc(row.error) + '</p>' : "") +
    (row.wait_reason.length ? '<div class="details-error">' + reasons(row.wait_reason) + '</div>' : "") +
    '<div class="detail-block"><h3>Шаги расчёта</h3>' + row.steps.map(step).join("") + '</div>' +
    '<details data-panel="versions" ' + (expanded.has("versions") ? "open" : "") + '><summary>Версии источников (' +
    row.versions.length + ')</summary><ul>' + (names || "<li>Версии фиксируются на старте.</li>") + '</ul></details>' +
    (conflicts ? '<details data-panel="conflicts" ' + (expanded.has("conflicts") ? "open" : "") +
      '><summary>Конфликты (' + row.conflicts.length + ')</summary><ul>' + conflicts + '</ul></details>' : "") +
    '<div class="detail-actions">' + buttons.join("") +
    '<button class="text-button" data-journal="' + esc(row.run_id) + '">Открыть журнал</button></div>';
}
function renderLaunch(detail, result, sources) {
  const sourceNames = new Set(processes[$("process").value]?.sources || []);
  $("launch-sources").innerHTML = table(["Таблица","Версия","Доступность","Строки"],
    sources.filter((row) => sourceNames.has(row.source_table)).slice(0,5).map((row) => [
      '<span class="mono">' + esc(row.source_table) + '</span>',
      row.version ? "v" + row.version : "—",
      row.row_count ? pill("Доступен","good") : pill(row.version ? "Пустая поставка" : "Нет поставки","warn"),
      esc(row.row_count)]), "Выберите процесс, чтобы увидеть его источники.");
  $("launch-detail").hidden = !detail;
  if (!detail) {
    $("decision").innerHTML = "<p>Решение появится после отправки запроса.</p>";
    $("launch-result").innerHTML = "<p>Итог появится после публикации.</p>";
    return;
  }
  $("decision").innerHTML = '<p>' + pill(decisions[detail.verdict], detail.verdict === "reject" ? "bad" : detail.verdict === "queue" ? "warn" : "good") +
    '　' + runLink(detail.run_id) + '</p>' +
    (detail.wait_reason.length ? reasons(detail.wait_reason) : requestInfo?.run_id === detail.run_id && requestInfo.reasons.length ? reasons(requestInfo.reasons) : "") +
    '<p>Статус ' + statusPill(detail.status) + '</p>';
  $("launch-result").innerHTML = result ? '<p><strong>' +
    (detail.process_id === "A" ? "Счета: " + esc(result.summary.accounts_count) : esc(label(detail.process_id)) + ": " + numeric(result.summary.risk_value)) +
    '</strong></p><p>Дата расчёта ' + esc(detail.business_date) + '</p><button class="text-button" data-result="' + esc(detail.run_id) + '">Открыть результат</button>'
    : '<p>' + esc(detail.error || "Итог появится после публикации.") + '</p>';
  renderDetails("launch-detail", detail);
}
function renderSources(items) {
  $("source-table").innerHTML = table(["Таблица","Версия","Доступность","Читатели / запись","Действия"], items.map((row) => {
    const ready = row.version && row.row_count;
    const pending = row.pending_version;
    const readerList = row.readers.map((reader) => runLink(reader.run_id) + ' <small>(v' + reader.version + ')</small>').join(", ");
    const action = (mode,title) => '<button class="secondary" data-source="' + esc(row.source_table) + '" data-mode="' +
      mode + '" ' + (pending ? "disabled" : "") + '>' + title + '</button>';
    return ['<span class="mono">' + esc(row.source_table) + '</span>' + (row.filename ? '<br><small class="muted-text">' + esc(row.filename) + '</small>' : ""),
      row.version ? 'v' + row.version : "—", ready ? pill("Доступен","good") + "　" + row.row_count + " строк" :
        pill(row.version ? "Пустая поставка" : "Нет поставки","warn"),
      (readerList || "Свободен") + (pending ? '<br>' + pill("Запись v" + pending + " ожидает","warn") : ""),
      row.version ? '<div class="inline-actions">' + action("versioned","Новая версия") + action("exclusive","Эксклюзивно") + '</div>' : "—"];
  }), "Источники ещё не зарегистрированы.");
}
function resultMetric(row) {
  if (row.process_id !== "A") return numeric(row.risk_value);
  return esc(row.accounts_count) + " счетов";
}
function renderResults(results, audit, history, result) {
  $("results-table").innerHTML = table(["Run ID","Процесс","Дата расчёта","Итог","Опубликовано"],
    listPage("results",results).map((row) => ['<button class="text-button mono" data-result="' + esc(row.run_id) +
      '" title="' + esc(row.run_id) + '">' + esc(row.run_id.slice(0,8)) + '</button>',esc(label(row.process_id)),esc(row.business_date),
      resultMetric(row),date(row.finished_at)]), "Опубликованные результаты не найдены.");
  $("audit-table").innerHTML = table(["Время","Run ID","Процесс","Шаг","Сообщение"],
    listPage("audit",audit).map((row) => [date(row.logged_at),runLink(row.run_id),esc(label(row.process_id)),
      esc(stepNames[row.step_name]),(row.level === "error" ? pill("Ошибка","bad") + " " : "") + esc(row.message)]),
    "События по этому запросу не найдены.");
  $("history-table").innerHTML = table(["Run ID","Процесс","Статус","Дата запроса","Дата расчёта","Время"],
    listPage("history",history).map((row) => [runLink(row.run_id),esc(label(row.process_id)),statusPill(row.status),
      esc(row.request_date),esc(row.business_date),seconds(row.execution_seconds)]), "Запуски по этому запросу не найдены.");
  renderPublished(result);
}
function renderPublished(result) {
  const target = $("published-detail");
  target.hidden = !result;
  if (!result) return;
  const summary = result.summary;
  const isA = Object.hasOwn(summary,"accounts_count");
  const expanded = target.querySelector("details[open]") && target.dataset.runId === summary.run_id;
  target.dataset.runId = summary.run_id;
  const items = [["Дата расчёта",esc(summary.as_of_date)],["Набор данных",result.dataset === "fixture" ? "Контрольный" : "Из репозитория"]];
  let rows;
  if (isA) {
    items.push(["Счета",esc(summary.accounts_count)],["Статусы",["force_close","margin_call","stress_warning","ok"].map((key) =>
      pill(riskStatuses[key.toUpperCase()][0] + " " + summary[key],riskStatuses[key.toUpperCase()][1])).join(" ")],
      ["IM / стресс, реальные средства",numeric(summary.im_total) + " / " + numeric(summary.stress_total)],
      ["Средства / дефицит, реальные",numeric(summary.funds_total) + " / " + numeric(summary.deficit_total)],
      ["Синтетические средства, счетов",esc(summary.synthetic_accounts)],
      ["IM / стресс, синтетические средства",numeric(summary.synthetic_im) + " / " + numeric(summary.synthetic_stress)],
      ["Средства / дефицит, синтетика",numeric(summary.synthetic_funds) + " / " + numeric(summary.synthetic_deficit)]);
    rows = table(["Счёт","Статус","IM","Стресс","Средства","Источник средств","Покрытие"], result.rows.map((row) => [
      '<span class="mono">' + esc(row.account) + '</span>',pill(...(riskStatuses[row.status] || [row.status])),
      numeric(row.im),numeric(row.stress),numeric(row.funds),esc(fundsNames[row.funds_source]),numeric(row.k)]), "Счетов с положительным IM нет.");
    if (result.total > 25) rows += '<div class="detail-actions"><button class="secondary" data-offset="-25" ' +
      (offset ? "" : "disabled") + '>Назад</button><span>' + (offset + 1) + '–' + Math.min(offset + 25,result.total) +
      ' из ' + result.total + '</span><button class="secondary" data-offset="25" ' + (offset + 25 < result.total ? "" : "disabled") + '>Далее</button></div>';
  } else {
    items.push(["Риск",numeric(summary.risk_value)],["NPV / валовая оценка",numeric(summary.npv_total) + " / " + numeric(summary.gross)],
      ["Чувствительности",numeric(summary.s_total)],["Сделки / пустой NPV",esc(summary.trades_used) + " / " + esc(summary.npv_missing)],
      ["Чистая позиция РЕПО",numeric(summary.net_repo_total)]);
    rows = "<h3>Топ книг по абсолютному NPV</h3>" + table(["Место","Книга","NPV","Доля"], result.rows.map((row) => [
      esc(row.rank_abs_npv),esc(row.book),numeric(row.npv_b),row.share_b == null ? "—" : numeric(Number(row.share_b) * 100) + "%"]),
      "Книг с числовым NPV нет.");
  }
  target.innerHTML = '<div class="section-heading"><span class="section-icon">' + icon("chart") + '</span><div><h2>' +
    esc(isA ? "Обеспечение клиентов" : label(summary.process_id)) + '</h2><p class="mono">' + esc(summary.run_id) +
    '</p></div><button class="icon-button section-controls" data-close="result" aria-label="Закрыть результат">×</button></div>' +
    values(items) + rows + '<details ' + (expanded ? "open" : "") + '><summary>Метрики качества данных</summary><ul>' +
    Object.entries(result.metrics).map(([key,value]) => '<li><strong>' + esc(key) + '</strong> — ' + esc(JSON.stringify(value)) + '</li>').join("") +
    '</ul></details>';
}

async function refresh() 
{
  if (refreshing) return;
  clearTimeout(timer);
  refreshing = true;
  const version = revision;
  try {
    let health;
    try {
      health = await api("/health");
      updateHealth(health);
    } catch (error) {
      updateHealth(null);
      throw error;
    }
    if (!Object.keys(processes).length) {
      (await api("/processes")).forEach((item) => { processes[item.process_id] = item; });
      $("process").innerHTML = Object.values(processes).map((item) => '<option value="' + esc(item.process_id) + '">' + esc(item.title) + '</option>').join("");
    }
    const route = view;
    const details = (runId) => runId ? api("/runs/" + encodeURIComponent(runId)) : null;
    const result = (runId, start = 0) => runId ? api("/runs/" + encodeURIComponent(runId) + "/result?limit=25&offset=" + start) : null;
    if (route === "monitor") {
      const data = await Promise.all([api("/queue"),api("/runs"),api("/conflicts"),details(selected)]);
      busy = data[0].load > 0 || data[0].items.length > 0;
      if (version === revision) renderMonitor(...data);
    } else if (route === "launch") {
      const [detail,sources] = await Promise.all([details(launched),api("/sources")]);
      busy = ["queued","running"].includes(detail?.status);
      const output = detail?.status === "success" ? await result(detail.run_id) : null;
      if (version === revision) renderLaunch(detail, output, sources);
    } else if (route === "sources") {
      const data = await api("/sources");
      busy = data.some((row) => row.pending_version || row.readers.length);
      if (version === revision) renderSources(data);
    } else {
      busy = false;
      const suffix = "?run_id=" + encodeURIComponent(filter);
      const data = await Promise.all([api("/results" + suffix),api("/audit" + suffix),api("/runs" + suffix),result(published,offset)]);
      if (version === revision) renderResults(...data);
    }
    if (version === revision) rendered = true;
  } 
  catch (error) 
  {
  console.error(error);   // <-- добавить
  busy = false;
  if (version === revision && !rendered) notify(serviceOnline ? error.message : "Связь с backend недоступна.",true);
  } 
  finally 
  {
    refreshing = false;
    if (version !== revision) refresh();
    else schedule();
  }
}


function update() {
  revision++;
  refresh();
}
function openResult(runId) {
  published = runId;
  offset = 0;
  if (view === "results") update();
  else location.hash = "results";
}
$("run-search").addEventListener("input", (event) => {
  filter = event.target.value.trim();
  ["results","audit","history"].forEach((key) => { pages[key] = 0; });
  update();
});
$("process").addEventListener("change", update);
$("info").addEventListener("click", () => $("about").showModal());
$("launch-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const submit = event.target.querySelector("button");
  const data = Object.fromEntries(new FormData(event.target));
  data.strict_dates = data.strict_dates ? true : null;
  data.failure_at = data.failure_at || null;
  submit.disabled = true;
  try {
    requestInfo = await api("/runs",data);
    launched = requestInfo.run_id;
    update();
  } catch (error) {
    notify(error.message,true);
  } finally {
    submit.disabled = false;
  }
});
document.addEventListener("click", async (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  const data = button.dataset;
  if (data.run) {
    selected = data.run;
    if (view === "monitor") update();
    else location.hash = "monitor";
  } else if (data.result) {
    openResult(data.result);
  } else if (data.journal) {
    filter = $("run-search").value = data.journal;
    ["results","audit","history"].forEach((key) => { pages[key] = 0; });
    if (view === "results") update();
    else location.hash = "results";
  } else if (data.close) {
    if (data.close === "monitor") selected = "";
    else published = "";
    update();
  } else if (data.page) {
    pages[data.page] = (pages[data.page] || 0) + Number(data.shift);
    update();
  } else if (data.offset) {
    offset += Number(data.offset);
    update();
  } else if (data.action || data.source) {
    button.disabled = true;
    try {
      if (data.source) {
        const response = await api("/sources/" + encodeURIComponent(data.source) + "/update",{mode:data.mode});
        notify(response.applied ? "Активирован снимок v" + response.version : "Запись ждёт завершения чтения.");
      } else {
        const response = await api("/runs/" + encodeURIComponent(data.id) + "/" + data.action,{});
        if (data.action === "retry") {
          if (view === "launch") launched = response.run_id;
          else selected = response.run_id;
          requestInfo = response;
        }
      }
      update();
    } catch (error) {
      notify(error.message,true);
    } finally {
      button.disabled = false;
    }
  }
});
const local = new Date();
$("request-date").value = [local.getFullYear(),String(local.getMonth()+1).padStart(2,"0"),String(local.getDate()).padStart(2,"0")].join("-");
window.addEventListener("hashchange", showView);
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
showView();
