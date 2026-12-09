# Индивидуальный пайплайн переобучения и A/B-теста

Учебный стенд для Windows с Docker Desktop в режиме Linux. Две модели принимают решение о звонке по данным UCI Bank Marketing. Airflow проверяет дрейф, запускает PyCaret и регистрацию кандидата. Flask принимает прогнозы и обратную связь. Второй DAG сравнивает средний условный доход на заявку и принимает решение о стадии модели. [Условие](УСЛОВИЕ.md) · [Спецификация](SPEC.md) · [Журнал работы](ЖУРНАЛ_РАБОТЫ.md)

## Первый запуск

Откройте PowerShell в каталоге этого задания. Запустите Docker Desktop. Для первой сборки нужен интернет для загрузки образов, Python-пакетов и открытого архива UCI. В использованной конфигурации Docker располагает примерно 8 ГБ памяти. Порты по умолчанию — 18080, 15000 и 18081. При необходимости скопируйте `.env.example` в `.env` и измените значения до запуска.

```powershell
docker info --format '{{.ServerVersion}} {{.OSType}}'
powershell -ExecutionPolicy Bypass -File .\scripts\run.ps1
```

Сценарий собирает ML-образ, запускает сервисы, проверяет загрузку модели через Registry, подготавливает данные и исходную версию A, выполняет контрольный и положительный запуски DAG, воспроизводит HTTP-трафик и запускает итоговый анализ. Каждый участник основного эксперимента получает свой прогноз и обратную связь. При прерывании генератор продолжает с первого незавершённого события. Результаты появляются в каталоге `reports`. Первый запуск занимает время на загрузку образов и обработку 18 000 основных HTTP-запросов.

## Запуск по шагам и защита

Команды ниже соответствуют этапам полного сценария. Выполняйте их из папки задания. При поэтапной защите можно остановиться после регистрации B, открыть Registry и только затем подать трафик.

1. Поднимите сервисы, проверьте Registry и создайте A. Версия A появится в Production. Манифест показывает границы временных выборок и контрольные суммы.

   ```powershell
   docker compose build worker
   docker compose up -d --no-build
   docker compose ps
   docker compose exec -T worker python -m pipeline.cli smoke
   docker compose exec -T worker python -m pipeline.cli init
   docker compose exec -T worker python -m pipeline.cli natural
   ```

2. Откройте Airflow. Имя пользователя `admin`. Пароль для вашего стенда выводит команда ниже. Нажмите на DAG `monitor_and_retrain`. Скрипт `trigger.py` снимает паузу, запускает DAG в планировщике, ждёт завершения и сохраняет ID запуска и состояния задач. Сначала выполните контроль, затем сценарий искусственного сдвига. В интерфейсе выберите запуск по ID из JSON, откройте Graph, затем задачу и вкладку Logs. Контрольный запуск должен пропустить `train_pycaret`. Во втором запуске откройте `train_pycaret`, `register_staging` и `open_ab`. Ежедневный запуск использует контрольную партию по умолчанию. Для выбора текущей партии создайте в `data/active_window.json` объект `{"scenario":"natural"}`. Конфигурация конкретного ручного запуска имеет приоритет. [Airflow](http://localhost:18080)

   ```powershell
   docker compose exec -T airflow cat /opt/airflow/standalone_admin_password.txt
   docker compose exec -T airflow python /opt/homework/scripts/trigger.py monitor_and_retrain control --scenario control
   docker compose exec -T airflow python /opt/homework/scripts/trigger.py monitor_and_retrain shifted --scenario shifted
   ```

3. Откройте `reports/drift_control.html` и `drift_shifted.html`. Сравните распределения с порогом 0,5. В MLflow откройте **Experiments → bank-pycaret** и сравните модели. Таблица сохранена в `reports/pycaret_shifted.csv`. В **Models → bank-deposit** проверьте версии A в Production и B в Staging. В `reports/ab_plan.json` уже записаны цены, целевая выборка, бизнес-метрика и правило выпуска. [MLflow](http://localhost:15000)

4. Запустите оценку до подачи трафика. Ожидаемый ответ — `waiting_for_data`. Затем выполните отдельную демонстрацию весов и основной эксперимент. Команда `demo` проверяет изменение долей, повторные сообщения и обработку некорректного запроса. В `reports/router_demo.json` видны обе пары счётчиков и ошибка. Во время `replay` прогресс выводится каждые 500 заявок. В таблице `events` внутри Docker-тома сохраняются признаки, прогноз, версия, время, фактический ответ, реакция и доход. [Проверка Flask](http://localhost:18081/health)

   ```powershell
   docker compose exec -T airflow python /opt/homework/scripts/trigger.py evaluate_ab before
   docker compose exec -T worker python -m pipeline.cli demo
   docker compose exec -T worker python -m pipeline.cli replay
   ```

5. Закройте эксперимент через DAG, откройте `reports/ab_result.json` и сравните версии в Registry. Команда `controls` дополнительно проверяет условный выпуск и сохранение A на специально подготовленных исходах под отдельным именем модели. В `reports/event_examples.csv` можно проследить несколько отдельных заявок. Полный журнал хранится в сжатом CSV. Краткий отчёт собирается из фактических результатов.

   ```powershell
   docker compose exec -T airflow python /opt/homework/scripts/trigger.py evaluate_ab final
   docker compose exec -T worker python -m pipeline.cli controls
   docker compose exec -T worker python -m pipeline.report
   ```

## Повтор и диагностика

`docker compose stop` останавливает стенд. `docker compose start` запускает сохранённые контейнеры. Именованные тома хранят базу Registry, артефакты моделей, события и историю Airflow. Повторный расчёт закрытого эксперимента возвращает сохранённый результат. Для независимого повторения используйте свежую копию проекта, свободные порты в `.env` и отдельное имя `COMPOSE_PROJECT_NAME` в той же `.env`. Данные UCI будут загружены при инициализации, если исходный архив отсутствует.

При ошибке сначала посмотрите задачу в Airflow и ответ рабочего сервиса. Сбой загрузки модели диагностируется в логах роутера или MLflow. Если недоступен Docker Engine, запустите Docker Desktop и дождитесь успешного ответа `docker info`.

```powershell
docker compose ps
docker compose logs --tail 80 worker router mlflow
docker compose exec -T airflow airflow dags list-import-errors
```

Исторические метки, моделируемые реакции, параметры экономики и правила анализа описаны в спецификации. [UCI Bank Marketing](https://archive.ics.uci.edu/dataset/222/bank%2Bmarketing) · [Спецификация](SPEC.md)

Данные предоставили S. Moro, P. Rita и P. Cortez (2014). Для учебного эксперимента строки распределены по времени, из входов убрана длительность звонка и в демонстрационном сценарии сдвинут Euribor. В журналах дополнительно рассчитаны прогнозы, реакции и условный доход. [Bank Marketing, DOI 10.24432/C5K306](https://doi.org/10.24432/C5K306) · [Лицензия данных CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
