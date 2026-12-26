"""Read only the rows needed for the current table view."""
import csv
from contextlib import closing, contextmanager
from html import escape
from itertools import islice

# Bound the number of DOM nodes per page without dropping columns.
PAGE_CELLS = 50_000
PAGE_ROWS = 5_000


@contextmanager
def _rows(path):
    suffix = path.suffix.lower()
    if suffix in (".csv", ".tsv"):
        with path.open(encoding="utf-8-sig", newline="") as stream:
            separator = "\t"
            if suffix == ".csv":
                try:
                    separator = csv.Sniffer().sniff(stream.readline(8192), delimiters=",;\t|").delimiter
                except csv.Error:
                    separator = ","
                stream.seek(0)
            yield (row for row in csv.reader(stream, delimiter=separator) if row)
    elif suffix == ".xlsx":
        from openpyxl import load_workbook

        with closing(load_workbook(path, read_only=True, data_only=True)) as book:
            yield book.worksheets[0].iter_rows(values_only=True)
    else:
        from xlrd import open_workbook

        with open_workbook(path, on_demand=True) as book:
            sheet = book.sheet_by_index(0)
            yield (sheet.row_values(i) for i in range(sheet.nrows))


def _row(values, tag):
    return "<tr>" + "".join(
        f"<{tag}>{escape(str(value)) if value is not None else ''}</{tag}>" for value in values
    ) + "</tr>"


def table_preview(path, page=0, *, ru=False, dark=False):
    with _rows(path) as rows:
        header = next(rows, ())
        if not header:
            return "Пустая таблица" if ru else "Empty table"
        size = max(1, min(PAGE_ROWS, PAGE_CELLS // len(header)))
        start = page * size
        data = list(islice(rows, start, start + size))
        more = next(rows, None) is not None

    def link(number, label):
        theme = "&amp;dark" if dark else ""
        return f'<a href="?page={number}{theme}">{label}</a>'

    count = f"{start + 1}–{start + len(data)}" if page or more else str(len(data))
    summary = (f"Строки {count} · Столбцы {len(header)}" if ru else
               f"Rows {count} · Columns {len(header)}")
    back = link(page - 1, "Назад" if ru else "Previous") if page else ""
    forward = link(page + 1, "Далее" if ru else "Next") if more else ""
    body = "".join(_row(row, "td") for row in data)
    return (f"<nav>{summary}{back}{forward}</nav>"
            f'<div class="sheet"><table><thead>{_row(header, "th")}</thead>'
            f"<tbody>{body}</tbody></table></div>")
