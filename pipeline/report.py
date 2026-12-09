import json

from .data import REPORTS


def read(name):
    return json.loads((REPORTS / name).read_text(encoding="utf-8"))


def main():
    plan = read("ab_plan.json")
    result = read("ab_result.json")
    groups = result["groups"]
    candidate = read(f"candidate_{plan['scenario']}.json")
    rows = []
    for name, key, decimals in [("Заявки", "n", 0), ("Звонки", "calls", 0), ("Доля звонков", "call_rate", 4),
                                 ("Конверсия среди получивших звонок", "conversion_on_calls", 4),
                                 ("Условный доход на заявку", "mean_profit", 4), ("Accuracy", "accuracy", 4),
                                 ("Precision", "precision", 4), ("Recall", "recall", 4),
                                 ("F1", "f1", 4), ("ROC-AUC", "roc_auc", 4)]:
        values = ["—" if groups[k][key] is None else f"{groups[k][key]:.{decimals}f}" for k in ("A", "B")]
        rows.append(f"| {name} | {values[0]} | {values[1]} |")
    ci = result["ci95"]
    control = read("drift_control.json")
    shift = read("drift_shifted.json")
    natural = read("drift_natural.json")
    decision = "Выпущена версия B" if result["decision"] == "promote" else "Сохранена версия A"
    text = f"""# Отчёт. Переобучение и A/B-тест

На исторических данных UCI Bank Marketing модель выбирала, кому предложить депозит. Действие принималось до звонка при вероятности от 0,10. Трафик синтетический, ответ о депозите взят из истории. Реакция на смоделированный звонок восстановлена по этому ответу. Вывод относится к учебному воспроизведению и условным ценам.

## Дрейф и обучение

Airflow запустил проверку нормированного расстояния Вассерштейна по euribor3m при пороге 0,5. Для контрольной партии расстояние составило {control['score']:.4f}, для более поздней исторической партии {natural['score']:.4f}, для искусственного сдвига {shift['score']:.4f}. В эксперименте использован сценарий {plan['scenario']}. PyCaret сравнил три модели по ROC-AUC на временных блоках. Выбрана {candidate['winner']}, ROC-AUC на независимой валидации {candidate['metrics']['roc_auc']:.4f}. В эксперимент поступили версии A={plan['versions']['A']} и B={plan['versions']['B']}.

## Эксперимент

Одна строка воспроизводит отдельного участника. У банка встречаются повторные контакты, идентификаторы реальных клиентов недоступны. Стоимость звонка 10, доход от принятого предложения 100, пропуск даёт ноль. Среднее считается по всем назначенным заявкам. До старта заданы эффект 3 единицы, двусторонний уровень значимости 5%, мощность 80%, верхняя граница стандартного отклонения 50. Нормальное приближение дало {plan['required_per_arm']} наблюдение на группу. Запланированы {plan['target_per_arm']} на вариант, поток {plan['arrivals_per_day']} заявок в сутки и окно {plan['days']} моделируемых суток. Средний результат A на предварительной проверке {plan['baseline_validation_mean']:.4f}.

| Метрика | A | B |
| --- | ---: | ---: |
{chr(10).join(rows)}

Матрицы ошибок в порядке [[TN, FP], [FN, TP]] составили {groups['A']['confusion_matrix']} для A и {groups['B']['confusion_matrix']} для B.

Разность средних B−A составила **{result['difference']:.4f}** условной единицы на заявку. 95%-й доверительный интервал [{ci[0]:.4f}, {ci[1]:.4f}], двусторонний тест Уэлча дал p = {result['p_value']:.6g}. **{decision}.** Стадии в MLflow после решения — {result['stages']}. Это однократный анализ после закрытия окна. Проверку механизма на специально сконструированных исходах см. в controlled_checks.json.

Рядом с отчётом сохранены HTML Evidently, таблица PyCaret, план эксперимента, полные журналы событий, результаты теста и состояния задач Airflow.
"""
    (REPORTS / "ОТЧЁТ.md").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
