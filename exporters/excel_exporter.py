import json
from datetime import datetime

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HEADER = PatternFill("solid", fgColor="15364A")
STRIPE = PatternFill("solid", fgColor="EDF6F5")
HEADING = Font(name="Calibri", size=11, bold=True, color="FFFFFF")


def write_excel(path, sheets):
    book = Workbook()
    book.remove(book.active)
    for title, (columns, rows) in sheets.items():
        sheet = book.create_sheet(title)
        sheet.freeze_panes = "A2"
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.sheet_properties.tabColor = "137E77" if title in ("Products", "Businesses") else "446987"
        sheet.sheet_view.showGridLines = False
        sheet.row_dimensions[1].height = 27
        widths = [len(key) + 6 for key in columns]
        sheet.append(columns)
        for cell in sheet[1]:
            cell.font, cell.fill = HEADING, HEADER
            cell.alignment = Alignment(vertical="center")
        for index, row in enumerate(rows, 2):
            for col, key in enumerate(columns, 1):
                value = row.get(key)
                if isinstance(value, (list, dict)):
                    value = json.dumps(value, ensure_ascii=False)
                if key == "scraped_at" and value:
                    try:
                        value = datetime.fromisoformat(value).replace(tzinfo=None)
                    except ValueError:
                        pass
                if isinstance(value, str):
                    value = ILLEGAL_CHARACTERS_RE.sub("", value)
                cell = sheet.cell(index, col, value)
                if isinstance(value, str):
                    cell.data_type = "s"
                if index % 2 == 0:
                    cell.fill = STRIPE
                if key == "price":
                    cell.number_format = "#,##0.00"
                if key == "win_pct":
                    cell.number_format = "0.0%"
                if key == "scraped_at":
                    cell.number_format = 'yyyy-mm-dd hh:mm:ss "UTC"'
                if key == "population":
                    cell.number_format = "#,##0"
                widths[col - 1] = min(55, max(widths[col - 1], len(str(value)) + 3))
        sheet.auto_filter.ref = sheet.dimensions
        for i, width in enumerate(widths, 1):
            sheet.column_dimensions[get_column_letter(i)].width = max(13, width)
    book.save(path)
