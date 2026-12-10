#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""xlsx.py — Excel для бота: прочитать присланную таблицу целиком или собрать свою. openpyxl + pandas из образа.

  xlsx.py read  ФАЙЛ.xlsx [--sheet ИМЯ] [--max-rows N] [--csv ПАПКА]   — все листы → markdown (по умолчанию до 200 строк на лист);
                                                                         --csv сохраняет каждый лист в CSV для точной работы
  xlsx.py write ВЫХОД.xlsx --from ДАННЫЕ.csv|ДАННЫЕ.json [--sheet ИМЯ] [--title "Заголовок"]
                JSON = список объектов (одинаковые ключи) или {"Лист1": [...], "Лист2": [...]}.
                Шапка жирная на светлой подложке, автофильтр, автоширина колонок (узкие — узкие, длинный текст переносится),
                числа остаются числами, ссылки http(s) — кликабельные, первая строка закреплена.
Печатает путь результата в JSON: {"file": "...", "telegram": "MEDIA:..."} — вставить в ответ как есть.
"""
import argparse, csv, json, os, sys


def read(path, sheet, max_rows, csv_dir):
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    names = [sheet] if sheet else wb.sheetnames
    for name in names:
        ws = wb[name]
        rows = [[("" if v is None else str(v)) for v in r] for r in ws.iter_rows(values_only=True)]
        rows = [r for r in rows if any(c.strip() for c in r)]
        print("### Лист «%s»: %d строк × %d колонок\n" % (name, len(rows), max((len(r) for r in rows), default=0)))
        if csv_dir:
            os.makedirs(csv_dir, exist_ok=True)
            p = os.path.join(csv_dir, "%s.csv" % name.replace("/", "_"))
            with open(p, "w", encoding="utf-8", newline="") as f:
                csv.writer(f).writerows(rows)
            print("CSV:", p)
        if not rows:
            continue
        w = max(len(r) for r in rows)
        head = rows[0] + [""] * (w - len(rows[0]))
        print("| " + " | ".join(c.replace("|", "/")[:40] for c in head) + " |")
        print("|" + "---|" * w)
        for r in rows[1:max_rows + 1]:
            r = r + [""] * (w - len(r))
            print("| " + " | ".join(c.replace("|", "/").replace("\n", " ")[:40] for c in r) + " |")
        if len(rows) - 1 > max_rows:
            print("… ещё %d строк (используй --max-rows или --csv для полного чтения)" % (len(rows) - 1 - max_rows))
        print()


def write(out, src, sheet, title):
    import openpyxl
    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
    from openpyxl.utils import get_column_letter
    if src.lower().endswith(".json"):
        data = json.load(open(src, encoding="utf-8"))
        sheets = data if isinstance(data, dict) else {sheet or "Лист1": data}
    else:
        with open(src, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))
        keys = rows[0] if rows else []
        sheets = {sheet or "Лист1": [dict(zip(keys, r)) for r in rows[1:]]}
    wb = openpyxl.Workbook(); wb.remove(wb.active)
    for name, items in sheets.items():
        ws = wb.create_sheet(str(name)[:31] or "Лист1")
        r0 = 1
        if title:
            ws.cell(row=1, column=1, value=title).font = Font(bold=True, size=14); r0 = 3
        keys = list(items[0].keys()) if items else []
        for j, k in enumerate(keys, 1):
            c = ws.cell(row=r0, column=j, value=k); c.font = Font(bold=True)
            c.alignment = Alignment(wrap_text=True, vertical="center")
            c.fill = PatternFill("solid", fgColor="F3ECDD"); c.border = Border(bottom=Side(style="thin", color="A27C2E"))
        for i, it in enumerate(items, r0 + 1):
            for j, k in enumerate(keys, 1):
                v = it.get(k)
                if isinstance(v, str):
                    t = v.replace(" ", "").replace(",", ".")
                    try:
                        v = float(t) if "." in t else int(t)
                    except ValueError:
                        pass
                cell = ws.cell(row=i, column=j, value=v)
                if isinstance(v, str) and v.startswith(("http://", "https://")) and " " not in v:
                    cell.hyperlink = v; cell.font = Font(color="0563C1", underline="single")
                if isinstance(v, str) and len(v) > 45:
                    cell.alignment = Alignment(wrap_text=True, vertical="top")
        for j, k in enumerate(keys, 1):
            width = max([len(str(k))] + [len(str(it.get(k, ""))) for it in items]) if items else len(str(k))
            ws.column_dimensions[get_column_letter(j)].width = min(50, max(5, width + 2))
        ws.freeze_panes = ws.cell(row=r0 + 1, column=1)
        if items and keys:
            ws.auto_filter.ref = "A%d:%s%d" % (r0, get_column_letter(len(keys)), r0 + len(items))
    wb.save(out)
    print(json.dumps({"file": os.path.abspath(out), "telegram": "MEDIA:" + os.path.abspath(out), "sheets": list(sheets)}, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    r = sp.add_parser("read"); r.add_argument("file"); r.add_argument("--sheet"); r.add_argument("--max-rows", type=int, default=200); r.add_argument("--csv")
    w = sp.add_parser("write"); w.add_argument("out"); w.add_argument("--from", dest="src", required=True); w.add_argument("--sheet"); w.add_argument("--title")
    a = ap.parse_args()
    if a.cmd == "read":
        if not os.path.isfile(a.file):
            print("файл не найден:", a.file); return 1
        read(a.file, a.sheet, a.max_rows, a.csv)
    else:
        write(a.out, a.src, a.sheet, a.title)
    return 0


if __name__ == "__main__":
    sys.exit(main())
