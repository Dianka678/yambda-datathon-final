# Воспроизводимое обучение Listen+

[Постановка, устройство признаков и причины выбора метрик](../docs/ml.md)

Сначала подготовьте PostgreSQL и экспорт `data/ml/h1-features.parquet` по [инструкции БД](../sql/demo/README.md). Затем из корня проекта:

```bash
python -m pip install -r requirements-ml.txt
python ml/train_h1.py --input data/ml/h1-features.parquet \
  --output reports/experiments/ml-h1.json --model data/ml/h1-models.joblib \
  --calibration presentation/figures/06-ml-calibration.png
```

`ml-h1.json` содержит агрегаты без отдельных предсказаний. Снимок и веса сохраняются в игнорируемом `data/ml/`. Команда создания графика использует те же тестовые прогнозы, что и таблица. Для построения графика берутся группы прогнозов со 100 и более наблюдениями. Все непустые группы остаются в JSON.

Прогноз возврата на следующие сутки обучается отдельной командой на закреплённом Parquet. [Целевая переменная, результаты и воспроизведение](../reports/retention.md)

Для раздела «Модели» добавьте к команде обучения возврата `--ablation-output reports/experiments/retention-features.json`. Затем запустите:

```bash
python ml/publish_model_dashboard.py --snapshot data/ml/h1-features.parquet --models data/ml/h1-models.joblib
```

Публикатор проверяет хеш снимка глубины, сверяет прогнозы локальных весов с опубликованной ошибкой и сохраняет только агрегаты в `dashboard/model-data.js`.

[Сравнение CatBoost с историей самостоятельного выбора текущего артиста и без неё](../reports/catboost-artist-depth.md) содержит команду воспроизведения, ошибки моделей и проверку связи внутри слушателей.
