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

Проверка свежего выбора и сдвига источников для Listen+ сравнивает три модели на одинаковых стартах. [Результаты, признаки и команда](../reports/adaptive-depth.md#модель-глубины-и-проверка-признаков)
