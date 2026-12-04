# Демонстрационная PostgreSQL для H1

Проверена на отдельном PostgreSQL **16.2** на Windows. База `yambda_demo` доступна на `127.0.0.1:55432`. На сервере загружены **590 351** реальные строки закреплённого Parquet. Это вся доступная история пользователей из хеш-бакета H1 `SHA256(uid) % 100 = 0`. Полные 47,79 млн событий использованы для EDA на Parquet. [Агрегаты проверки](../../reports/experiments/postgres-demo-h1.json)

## Как устроена база

```mermaid
erDiagram
    LOAD_BATCH ||--o{ EVENT : contains
    LOAD_BATCH ||--o{ RUN_BATCH : selected
    ANALYSIS_RUN ||--o{ RUN_BATCH : includes
    ANALYSIS_RUN ||--o{ FIRST_LISTEN : defines
    ANALYSIS_RUN ||--o{ PAIR_LISTEN_COUNTS : defines
    ANALYSIS_RUN ||--o{ FIRST_LISTEN_DEPTH_BY_LENGTH : defines
```

`core.load_batch` хранит UUID партии, версию, SHA-256, правило отбора и объём. `core.event` хранит исходные поля в типизированном виде с ключом `(batch_id, source_row)`. `source_row` — позиция строки в исходном Parquet с нуля. Дубли и пропуски остаются доступны аналитическим витринам. `analytics.run_batch` связывает версию аналитики с выбранной партией, а `first_listen` и `pair_listen_counts` дают по одной строке на `(analysis_run_id, uid, item_id)`. `first_listen_depth_by_length` содержит агрегаты по окну, длине и источнику. [Схема](001_schema.sql) · [Витрины](../README.md)

## Запуск на Windows

### Широкая когорта артистов

В локальной базе отдельно загружены **16 751 879 событий** бакетов 65–99 и **544 687 связей треков с артистами**. Таблицы research_artist.events, research_artist.item_artist и research_artist.release отделены от релиза H1. Частичный индекс по слушателю и времени используется для прослушиваний. Представление artist_single отдаёт однозначное соответствие. [Схема](006_artist_research.sql) · [SQL сверки](artist_switch_count.sql) · [Агрегаты](../../reports/experiments/postgres-artist-research.json)

Для повторной загрузки из корня проекта используйте те же настройки подключения, что ниже для H1:

~~~bash
python scripts/load_artist_research.py --input data/flat/50m/multi_event.parquet \
  --artist data/catalog/artist_item_mapping.parquet --psql /path/to/psql \
  --output reports/experiments/postgres-artist-research.json
~~~

Команда проверяет хеши, загружает строки через COPY, сверяет объём и повторяет SQL проверки. Повторный запуск использует подтверждённый снимок. SQL воспроизвёл **45 141 переключение у 2 790 слушателей**.

### Демонстрационная когорта H1

Нужны установленные бинарники PostgreSQL 16 или новее, PowerShell 7, Python и закреплённый Parquet по пути `data/flat/50m/multi_event.parquet`. Запуск создаёт отдельный кластер внутри игнорируемого `data/postgres-demo/` и требует SCRAM-аутентификацию на loopback. Пароль администратора генерируется локально и хранится в зашифрованном DPAPI-файле, доступном тому же пользователю Windows. Укажите свой каталог `bin`.

```powershell
$demoBin = 'C:\Program Files\PostgreSQL\16\bin'
./scripts/start_demo_postgres.ps1 -PostgresBin $demoBin
python -m pip install -r requirements-research.txt

$env:PGHOST = '127.0.0.1'
$env:PGPORT = '55432'
$env:PGUSER = 'yambda_admin'
$demoSecret = Get-Content data/postgres-demo/admin.dpapi | ConvertTo-SecureString
$env:PGPASSWORD = [System.Net.NetworkCredential]::new('', $demoSecret).Password
try {
    python scripts/load_demo_postgres.py --input data/flat/50m/multi_event.parquet `
        --psql (Join-Path $demoBin 'psql.exe') `
        --output reports/experiments/postgres-demo-h1.json
    if ($LASTEXITCODE -ne 0) { throw 'Demo import failed' }
}
finally { Remove-Item Env:PGPASSWORD }
```

Импорт сверяет SHA-256 и объём до загрузки, использует фиксированный `COPY FROM STDIN` и сохраняет строки транзакционно. Повтор с тем же файлом сохраняет идентификаторы партии и исходных строк, обновляет аналитический кэш и повторяет сверку. Открывать отдельную командную базу и выдавать доступы BI следует по [проектным правилам доступа](../../docs/security.md).

## Что показать в SQL

```sql
SELECT source, n_events, n_listen_plus,
       round(100.0 * n_listen_plus / nullif(n_events, 0), 2) AS listen_plus_pct
FROM analytics.listen_plus_by_source
WHERE analysis_run_id = '68fb7cc7-bea4-4dcf-9945-a8551fd6e7f0' AND period_key = 'late'
ORDER BY source;
```

| Источник | Пригодных первых событий | Listen+ | Доля |
|---|---:|---:|---:|
| Рекомендации | 20 160 | 14 976 | 74,29% |
| Самостоятельный выбор | 9 581 | 4 845 | 50,57% |

Импортёр сверяет N, L, охват и парные оценки с Parquet в обоих окнах. Счётчики пары прошли проверку суммы по источникам. Агрегаты глубины используются в [графике по длине](../../presentation/figures/03-h4.png).

Для отдельного вопроса про людей выполните [запрос охвата с Listen+](h1_user_reach.sql). В позднем окне у 80 из 85 слушателей рекомендаций и 85 из 97 слушателей самостоятельных стартов было хотя бы одно первое прослушивание глубже половины. Один человек входит в каждую группу максимум один раз, при использовании обоих источников может входить в обе. [Агрегаты](../../reports/experiments/h1-user-reach.json)

## Как база обслуживает дашборд и ML

| Слой | Гранулярность | Почему так |
|---|---|---|
| `core.load_batch`, `core.event` | Партия и одна исходная запись | Версию и SHA храним один раз на партию. У события отдельный ключ, исходные поля остаются доступными для аудита. |
| `analytics.analysis_run`, `analytics.run_batch` | Расчёт и связь расчёта с партиями | Разные расчёты могут ссылаться на одни данные. Для обновления отчёта можно зарегистрировать новую версию и сохранить старую. |
| `analytics.first_listen`, `analytics.pair_listen_counts` | Одна строка на пару в версии | Обычные `VIEW` хранят правила выбора и дедупликации в одном месте. Объём исходной БД от новых расчётов не растёт. |
| `bi.h1_kpi` и `bi.h1_dashboard` | Окно × длина × источник × версия | Осознанная денормализация для чтения. Материализованное представление сохраняет готовые знаменатели, медианы и точный охват. В итоговом срезе 24 агрегатные строки, витрина UI содержит только опубликованные версии. |
| `ml.h1_training` | Один прогнозируемый рекомендованный старт | Отдельный слой с временными признаками и меткой. Из него делается версионированный Parquet для воспроизводимого обучения. |

Триггер `bi.guard_h1_release` срабатывает при записи релиза. Он проверяет, что для раннего и позднего окон есть оба источника и допустимые числители. Содержательная сверка с Parquet выполняется перед публикацией в Python. Материализованная витрина обновляется пакетно. При построчном обновлении BI после каждого события повторялся бы дорогой расчёт, а пользователи могли бы видеть промежуточные числа.

После импорта выполните `python scripts/checkpoint_data.py --psql (Join-Path $demoBin 'psql.exe')` в том же окружении подключения. Скрипт применяет `004`, выполняет `REFRESH MATERIALIZED VIEW`, проверяет N/L/охват и медианы, фиксирует релиз и выгружает `dashboard/data.js` и `data/ml/h1-features.parquet`. Роли `dashboard_reader` и `ml_reader` читают только свою витрину. В локальном демонстрационном импорте администратор перед чтением переключает роль в транзакции. Пароль и подключение отсутствуют в браузерном коде. [Проверки ролей, триггера и временных признаков](../../tests/sql/dashboard_ml_checks.sql)

На локальной базе `EXPLAIN (ANALYZE, BUFFERS)` для позднего среза `bi.h1_dashboard` вернул две строки за **0,223 мс** выполнения. Из-за размера кэша PostgreSQL просканировал 24 строки. Это единичный замер кэша на демонстрационной базе, а полный `REFRESH` и объём другого развёртывания оцениваются отдельно.
