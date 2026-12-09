"""Build the hand-in copy from the verified Markdown report and real UI captures."""
from pathlib import Path
import re

from docx import Document
from docx.shared import Cm, Pt

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"


def main():
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.left_margin = section.right_margin = Cm(2)
    style = doc.styles["Normal"]
    style.font.name, style.font.size = "Calibri", Pt(11)
    table = None
    for line in (REPORTS / "ОТЧЁТ.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("|"):
            cells = [v.strip() for v in line.strip("|").split("|")]
            if all(re.fullmatch(r"[-: ]+", c) for c in cells):
                continue
            if table is None:
                table = doc.add_table(rows=0, cols=len(cells))
                table.style = "Light Shading Accent 1"
            for cell, value in zip(table.add_row().cells, cells):
                cell.text = value
            continue
        table = None
        if line.startswith("# "):
            doc.add_heading(line[2:], 0)
        elif line.startswith("## "):
            doc.add_heading(line[3:], 1)
        elif line:
            p = doc.add_paragraph()
            for part in re.split(r"(\*\*.*?\*\*)", line):
                run = p.add_run(part.strip("*"))
                run.bold = part.startswith("**")
    pictures = [("airflow_control", "Контрольная партия. Задача обучения пропущена."),
                ("airflow_shifted", "Партия с дрейфом. Выполнены обучение и регистрация B."),
                ("registry_before", "Registry при открытии эксперимента."),
                ("registry_after", "Registry после решения по бизнес-метрике."),
                ("airflow_final", "Задача оценки A/B-теста после закрытия окна."),
                ("registry_controlled_release", "Отдельная техническая проверка. Выпуск кандидата и архивирование прежней версии.")]
    available = [(file, title) for file, title in pictures if (REPORTS / "screens" / (file + ".png")).is_file()]
    for i, (file, title) in enumerate(available):
        if i % 2 == 0:
            doc.add_page_break()
            headings = ["Демонстрация в Airflow", "Версии моделей в MLflow", "Итог эксперимента и проверка выпуска"]
            doc.add_heading(headings[i // 2], 1)
        doc.add_paragraph(title)
        doc.add_picture(str(REPORTS / "screens" / (file + ".png")), width=Cm(16.3))
    doc.save(REPORTS / "Отчёт_пайплайн_и_AB.docx")


if __name__ == "__main__":
    main()
