#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mkdoc — единственный способ делать документы для пользователя.

Кегли и шрифты ЗАШИТЫ в эталоны (mkdoc_ref/), их не выбирает модель.
Зависимости только из образа: pandoc, soffice (LibreOffice), pymupdf (fitz).

  build  ФАЙЛ.md            → ФАЙЛ.docx (Word, Calibri 12) + ФАЙЛ.pdf (фирменный макет: обложка, PT Serif 14,
                               фото в паспарту; запасной путь — LibreOffice)
  pack   ИТОГ.pdf  A B C…    → один PDF: наши документы как есть, всё чужое
                               (сканы, фото, PDF третьих лиц) — фотокопией; печатает карту
                               страниц, с --опись собирает опись из фактической сборки
  check  ФАЙЛ.pdf|ФАЙЛ.docx  → кегли + повторяющиеся и пустые страницы;
                               код выхода 1 = отправлять НЕЛЬЗЯ
"""
import argparse, hashlib, os, re, shutil, subprocess, sys, tempfile, zipfile, warnings
warnings.filterwarnings("ignore")
for _extra in (os.path.join(os.path.dirname(os.path.abspath(__file__)), "pylib"),):
    if os.path.isdir(_extra) and _extra not in sys.path:
        sys.path.insert(0, _extra)
try:
    import pymupdf as fitz
except ImportError:
    import fitz

HERE = os.path.dirname(os.path.abspath(__file__))
REF_DOCX = os.path.join(HERE, "mkdoc_ref", "ref_docx.docx")
REF_PDF = os.path.join(HERE, "mkdoc_ref", "ref_pdf.docx")
PDF_ASSETS = os.path.join(HERE, "mkdoc_pdf")   # amlai.css, template.html, fonts/ — макет PDF (WeasyPrint)
WORDMARK = os.environ.get("MKDOC_WORDMARK", "").strip() or "Ассистент"   # имя ассистента в колонтитуле и на обложке
MARK = "mkdoc"            # метка в метаданных наших PDF
MIN_ANY = 12.0            # ни один символ текста мельче не допускается
PDF_BODY_MIN = 14.0       # основной текст крупного PDF — не меньше 14
DOCX_MIN = 12.0
RASTER_DPI = 150

# эмодзи, которых нет в шрифтах сервера → в PDF были бы «квадратики»
EMOJI_PDF = {"✅": "✔", "☑️": "✔", "✔️": "✔", "❌": "✘", "✖️": "✘", "⚠️": "⚠", "❗️": "!", "❗": "!",
             "⁉️": "?!", "❓": "?", "🔴": "●", "🟠": "●", "🟡": "●", "🟢": "●", "🔵": "●", "⚪️": "○",
             "⭐️": "★", "⭐": "★", "📌": "▸", "👉": "→", "➡️": "→", "⬅️": "←", "⬆️": "↑", "⬇️": "↓",
             "1️⃣": "1.", "2️⃣": "2.", "3️⃣": "3.", "4️⃣": "4.", "5️⃣": "5.", "6️⃣": "6.",
             "7️⃣": "7.", "8️⃣": "8.", "9️⃣": "9.", "🔟": "10."}
EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿️‍⃣]")


def die(msg, code=2):
    print("mkdoc: " + msg, file=sys.stderr)
    sys.exit(code)


def run(cmd, timeout=180):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        die("команда упала: %s\n%s" % (" ".join(cmd[:3]), (r.stderr or r.stdout)[-800:]))
    return r


KEEP = set("".join(EMOJI_PDF.values()))   # безопасные замены — не вырезать


def pdf_safe_markdown(text):
    for k, v in EMOJI_PDF.items():
        text = text.replace(k, v)
    return EMOJI_RE.sub(lambda m: m.group(0) if m.group(0) in KEEP else "", text)


def soffice_to_pdf(docx_path, outdir):
    prof = tempfile.mkdtemp(prefix="mkdoc_lo_")
    try:
        run(["soffice", "-env:UserInstallation=file://" + prof, "--headless",
             "--convert-to", "pdf", "--outdir", outdir, docx_path], timeout=240)
    finally:
        shutil.rmtree(prof, ignore_errors=True)
    pdf = os.path.join(outdir, os.path.splitext(os.path.basename(docx_path))[0] + ".pdf")
    if not os.path.exists(pdf):
        die("LibreOffice не создал PDF")
    return pdf


def stamp(pdf_path):
    d = fitz.open(pdf_path)
    md = d.metadata or {}
    md["keywords"] = MARK
    md["producer"] = "mkdoc"
    d.set_metadata(md)
    tmp = pdf_path + ".tmp"
    d.save(tmp, garbage=3, deflate=True)
    d.close()
    os.replace(tmp, pdf_path)


def is_ours(pdf_path):
    try:
        d = fitz.open(pdf_path)
        ok = MARK in ((d.metadata or {}).get("keywords") or "")
        d.close()
        return ok
    except Exception:
        return False


# ------------------------------------------------------- проверка пакета
def page_fingerprints(doc, dpi=36):
    """Отпечаток каждой страницы: текст, если он есть, иначе картинка в низком разрешении."""
    out = []
    for pg in doc:
        t = re.sub(r"\s+", " ", pg.get_text().strip())
        if len(t) >= 40:
            out.append(("текст", hashlib.sha1(t.encode()).hexdigest()))
        else:
            pm = pg.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY)
            out.append(("скан", hashlib.sha1(pm.samples).hexdigest()))
    return out


def blank_pages(doc, dpi=36):
    out = []
    for i, pg in enumerate(doc, 1):
        if pg.get_text().strip():
            continue
        b = pg.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY).samples
        if max(b) - min(b) < 12:
            out.append(i)
    return out


def package_report(path):
    d = fitz.open(path)
    groups = {}
    for i, fp in enumerate(page_fingerprints(d), 1):
        groups.setdefault(fp, []).append(i)
    dups = sorted([v for v in groups.values() if len(v) > 1], key=len, reverse=True)
    r = dict(pages=len(d), dups=dups, blanks=blank_pages(d))
    d.close()
    return r


def print_package_report(path, expected=None):
    r = package_report(path)
    ok = True
    print("  страниц: %d" % r["pages"])
    if expected is not None and expected != r["pages"]:
        ok = False
        print("  ✘ вставляли %d страниц, а в файле %d — что-то потерялось или задвоилось" % (expected, r["pages"]))
    if r["dups"]:
        ok = False
        print("  ✘ повторяющиеся страницы — %d групп, %d листов:" % (len(r["dups"]), sum(len(g) for g in r["dups"])))
        for g in r["dups"][:8]:
            tail = "…" if len(g) > 12 else ""
            print("     стр. %s%s — %d одинаковых" % (", ".join(map(str, g[:12])), tail, len(g)))
        if len(r["dups"]) > 8:
            print("     … ещё %d групп" % (len(r["dups"]) - 8))
    if r["blanks"]:
        print("  ⚠ пустые страницы: %s" % ", ".join(map(str, r["blanks"][:15])))
    if ok and not r["blanks"]:
        print("  ✔ повторов и пустых страниц нет")
    return ok


# ---------------------------------------------------------------- check
def pdf_report(path):
    d = fitz.open(path)
    sizes, small, pages_text, pages_img = {}, [], 0, 0
    for i, pg in enumerate(d, 1):
        has = False
        for b in pg.get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                for s in l["spans"]:
                    t = s["text"].strip()
                    if not t:
                        continue
                    has = True
                    sz = round(s["size"], 1)
                    sizes[sz] = sizes.get(sz, 0) + len(t)
                    if sz < MIN_ANY:
                        small.append((i, sz, t[:40]))
        pages_text += has
        pages_img += (not has)
    n = len(d)
    d.close()
    body = max(sizes, key=sizes.get) if sizes else None
    return dict(pages=n, text_pages=pages_text, image_pages=pages_img,
                sizes=dict(sorted(sizes.items())), body=body,
                min=min(sizes) if sizes else None, small=small)


def docx_sizes(path):
    """Эффективные кегли всех прогонов текста (run → стиль абзаца → basedOn → docDefaults)."""
    z = zipfile.ZipFile(path)
    styles = z.read("word/styles.xml").decode("utf-8", "replace")
    doc = z.read("word/document.xml").decode("utf-8", "replace")
    dflt = re.search(r"<w:rPrDefault>.*?<w:sz w:val=\"(\d+)\"", styles, re.S)
    default = int(dflt.group(1)) / 2 if dflt else 10.0
    st = {}
    for m in re.finditer(r"<w:style\b[^>]*w:styleId=\"([^\"]+)\"[^>]*>(.*?)</w:style>", styles, re.S):
        body = m.group(2)
        sz = re.search(r"<w:rPr>.*?<w:sz w:val=\"(\d+)\"", body, re.S)
        base = re.search(r"<w:basedOn w:val=\"([^\"]+)\"", body)
        st[m.group(1)] = (int(sz.group(1)) / 2 if sz else None, base.group(1) if base else None)

    def style_size(sid, depth=0):
        if not sid or sid not in st or depth > 20:
            return None
        sz, base = st[sid]
        return sz if sz is not None else style_size(base, depth + 1)

    found = {}
    for p in re.finditer(r"<w:p\b.*?</w:p>", doc, re.S):
        ptxt = p.group(0)
        ps = re.search(r"<w:pStyle w:val=\"([^\"]+)\"", ptxt)
        psz = style_size(ps.group(1) if ps else "Normal") or style_size("Normal") or default
        for r in re.finditer(r"<w:r\b.*?</w:r>", ptxt, re.S):
            rt = r.group(0)
            text = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", rt)).strip()
            if not text:
                continue
            rs = re.search(r"<w:rPr>.*?<w:sz w:val=\"(\d+)\"", rt, re.S)
            cs = re.search(r"<w:rStyle w:val=\"([^\"]+)\"", rt)
            sz = int(rs.group(1)) / 2 if rs else (style_size(cs.group(1)) if cs else None) or psz
            found[sz] = found.get(sz, 0) + len(text)
    return dict(sorted(found.items()))


def check(path, quiet=False, expected=None):
    ext = os.path.splitext(path)[1].lower()
    ok = True
    if ext == ".pdf":
        r = pdf_report(path)
        if r["small"]:
            ok = False
        if r["body"] is not None and r["body"] < PDF_BODY_MIN:
            ok = False
        if not quiet:
            print("PDF %s: %d стр. (%d с текстом, %d сканов/фото) | основной текст %s pt | минимум %s pt"
                  % (os.path.basename(path), r["pages"], r["text_pages"], r["image_pages"],
                     r["body"], r["min"]))
            if r["body"] is not None and r["body"] < PDF_BODY_MIN:
                print("  ✘ основной текст %s pt — меньше договорённых %s pt" % (r["body"], PDF_BODY_MIN))
            for pg, sz, t in r["small"][:12]:
                print("  ✘ стр. %d: %s pt «%s»" % (pg, sz, t))
            if len(r["small"]) > 12:
                print("  … ещё %d мелких фрагментов" % (len(r["small"]) - 12))
        if not quiet:
            ok = print_package_report(path, expected) and ok
    elif ext == ".docx":
        s = docx_sizes(path)
        bad = {k: v for k, v in s.items() if k < DOCX_MIN}
        ok = bool(s) and not bad
        if not s and not quiet:
            print("  ✘ в документе нет текста")
        if not quiet:
            print("DOCX %s: кегли→символов %s" % (os.path.basename(path), s))
            for k, v in bad.items():
                print("  ✘ %s pt — %d символов, меньше %s pt" % (k, v, DOCX_MIN))
    else:
        die("check понимает только .pdf и .docx")
    if not quiet:
        print("  ✔ ГОДЕН к отправке" if ok else "  ✘ НЕ ОТПРАВЛЯТЬ — исправь и проверь снова")
    return ok


# ---------------------------------------------------------------- макет PDF (WeasyPrint)
def split_front_matter(src):
    """(yaml_text|None, body). YAML — только если файл начинается с --- и есть закрывающий ---."""
    m = re.match(r"\A---[ \t]*\n(.*?)\n(?:---|\.\.\.)[ \t]*\n", src, re.S)
    return (m.group(1), src[m.end():]) if m else (None, src)


ADDRESSEE_RE = re.compile(r"^(?:\s*(?:справка|памятка|отч[её]т|документ|досье|подготовлено)\s+)?для\s+\S.*$", re.I)


def strip_addressee(src):
    """Клиент не хочет видеть «Справка для …» на обложке: вырезаем такой subtitle из YAML."""
    fm, body = split_front_matter(src)
    if fm is None:
        return src
    out = []
    for ln in fm.split("\n"):
        m = re.match(r"^subtitle\s*:\s*[\"']?(.*?)[\"']?\s*$", ln)
        if m and ADDRESSEE_RE.match(m.group(1)):
            continue
        out.append(ln)
    return "---\n" + "\n".join(out) + "\n---\n" + body


def yaml_quote(t):
    return '"' + t.replace("\\", "\\\\").replace('"', '\\"') + '"'


def prepare_pdf_markdown(src, fallback_title):
    """Заголовок документа берём из YAML `title:`; если его нет — из первой `# строки`
    (её убираем из тела, чтобы заголовок не задваивался на обложке)."""
    fm, body = split_front_matter(src)
    if fm is not None and re.search(r"^title\s*:", fm, re.M):
        return "---\n" + fm + "\n---\n\n" + body
    lines = body.lstrip("\n").split("\n")
    title = None
    for i, ln in enumerate(lines):
        if not ln.strip():
            continue
        m = re.match(r"#\s+(.+?)\s*#*\s*$", ln)
        if m:
            title = m.group(1)
            del lines[i]
        break
    title = title or fallback_title
    extra = (fm + "\n") if fm else ""
    return "---\n" + extra + "title: " + yaml_quote(title) + "\n---\n\n" + "\n".join(lines)


def weasy_ok():
    try:
        import weasyprint  # noqa: F401
        return os.path.isfile(os.path.join(PDF_ASSETS, "amlai.css"))
    except Exception:
        return False


def html_for_pdf(md_text, base_dir):
    tpl = os.path.join(PDF_ASSETS, "template.html")
    r = subprocess.run(["pandoc", "-f", "markdown+pipe_tables+grid_tables", "-t", "html5", "--section-divs",
                        "--wrap=none", "--template", tpl, "-V", "assets=file://" + PDF_ASSETS, "-V", "wordmark=" + WORDMARK],
                       input=md_text, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        die("pandoc (HTML) упал:\n" + (r.stderr or "")[-600:])
    html = r.stdout
    # «## 1. Заголовок» → номер золотым курсивом
    html = re.sub(r"(<h2[^>]*>)\s*(\d+)\.\s+", r'\1<span class="num">\2</span>', html)
    # последний абзац-оговорка («Это анализ…») — отдельный стиль
    html = re.sub(r"<p>(Это анализ[^<]*(?:<[^/][^>]*>[^<]*</[^>]+>[^<]*)*)</p>(\s*</section>)?\s*</main>",
                  r'<p class="disclaimer">\1</p>\2</main>', html)

    def figure_wide(m):          # горизонтальные фото не прижимаем вправо
        try:
            from PIL import Image
            src = m.group(2)
            pth = src[7:] if src.startswith("file://") else src
            pth = pth if os.path.isabs(pth) else os.path.join(base_dir, pth)
            w, h = Image.open(pth).size
            return m.group(0).replace("<figure", '<figure class="wide"', 1) if w > h * 1.15 else m.group(0)
        except Exception:
            return m.group(0)
    html = re.sub(r'<figure([^>]*)>\s*<img src="([^"]+)"', figure_wide, html)
    # ![подпись](фото){.full} — крупное фото во всю ширину, до полстраницы
    html = re.sub(r'<figure(?: class="wide")?>(\s*<img [^>]*class="[^"]*\bfull\b)', r'<figure class="wide full">\1', html)
    # заголовок работы + её фото + первый блок текста держим вместе (иначе фото уезжает от заголовка);
    # остальное содержимое раздела свободно переходит на следующую страницу
    html = re.sub(r'(<h3[^>]*>.*?</h3>)\s*(<figure>.*?</figure>)\s*(<p>.*?</p>|<ul>.*?</ul>)',
                  r'\1<div class="entry-head">\2\3</div>', html, flags=re.S)
    # длинный документ (3+ раздела) → отдельная обложка: вводный абзац уезжает на неё
    if len(re.findall(r"<h2[ >]", html)) >= 3:
        m = re.search(r"<main>\s*<p>(.*?)</p>", html, re.S)
        if m:
            html = html.replace(m.group(0), "<main>", 1)
            html = re.sub(r'<div class="orn"></div>\s*</header>',
                          lambda _m: '<div class="orn"></div>\n<p class="lead">%s</p>\n</header>' % m.group(1),
                          html, count=1)
        html = html.replace('<header class="cover">', '<header class="cover full">', 1)
    return html


def weasy_pdf(md_text, name, base_dir, out_pdf):
    from weasyprint import HTML
    html = html_for_pdf(prepare_pdf_markdown(md_text, name), base_dir)
    HTML(string=html, base_url=base_dir.rstrip("/") + "/").write_pdf(out_pdf)


# ---------------------------------------------------------------- build
def build(md, outdir=None):
    if not os.path.exists(md):
        die("нет файла " + md)
    for f in (REF_DOCX, REF_PDF):
        if not os.path.exists(f):
            die("нет эталона " + f)
    if not open(md, encoding="utf-8").read().strip():
        die("файл %s пустой — нечего собирать" % md)
    outdir = outdir or os.path.dirname(os.path.abspath(md))
    name = os.path.splitext(os.path.basename(md))[0]
    os.makedirs(outdir, exist_ok=True)
    out_docx = os.path.join(outdir, name + ".docx")
    out_pdf = os.path.join(outdir, name + ".pdf")
    tmp = tempfile.mkdtemp(prefix="mkdoc_")
    try:
        src = strip_addressee(open(md, encoding="utf-8").read())
        docx_md = os.path.join(tmp, "docx_" + name + ".md")
        open(docx_md, "w", encoding="utf-8").write(src)
        run(["pandoc", docx_md, "-f", "markdown+pipe_tables+grid_tables", "-o", out_docx,
             "--reference-doc", REF_DOCX, "--resource-path", os.path.dirname(os.path.abspath(md))])
        made = False
        if weasy_ok():
            try:
                weasy_pdf(pdf_safe_markdown(src), name, os.path.dirname(os.path.abspath(md)), out_pdf)
                made = True
            except Exception as e:     # макет не должен ронять выдачу документа
                print("mkdoc: ⚠ фирменный макет PDF не собрался (%s) — делаю запасным способом" % str(e)[:200],
                      file=sys.stderr)
        if not made:
            safe_md = os.path.join(tmp, name + ".md")
            open(safe_md, "w", encoding="utf-8").write(pdf_safe_markdown(src))
            big_docx = os.path.join(tmp, name + ".docx")
            run(["pandoc", safe_md, "-f", "markdown+pipe_tables+grid_tables", "-o", big_docx,
                 "--reference-doc", REF_PDF])
            pdf = soffice_to_pdf(big_docx, tmp)
            shutil.move(pdf, out_pdf)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    stamp(out_pdf)
    ok = check(out_docx) & check(out_pdf)
    print("\nMEDIA:" + out_docx)
    print("MEDIA:" + out_pdf)
    return ok


# ---------------------------------------------------------------- pack
def pack(out, items, opis=None):
    res = fitz.open()
    a4 = fitz.paper_rect("a4")
    карта = []
    for it in items:
        _first = res.page_count + 1
        if not os.path.exists(it):
            die("нет файла " + it)
        ext = os.path.splitext(it)[1].lower()
        if ext == ".pdf" and is_ours(it):
            src = fitz.open(it)
            res.insert_pdf(src)
            src.close()
            карта.append((os.path.basename(it), _first, res.page_count, "наш документ"))
            print("  + %s — наш документ, как есть" % os.path.basename(it))
            continue
        if ext == ".pdf":
            src = fitz.open(it)
            pages = [pg.get_pixmap(dpi=RASTER_DPI) for pg in src]
            src.close()
        elif ext in (".jpg", ".jpeg", ".png", ".webp", ".heic", ".bmp", ".tif", ".tiff"):
            pages = [fitz.Pixmap(it)]
        elif ext in (".md", ".docx"):
            die("%s: сначала сделай из него PDF через mkdoc build" % os.path.basename(it))
        else:
            die("%s: неизвестный тип файла" % os.path.basename(it))
        for pm in pages:
            if pm.alpha:
                pm = fitz.Pixmap(pm, 0)
            pg = res.new_page(width=a4.width, height=a4.height)
            m = 28
            box = fitz.Rect(m, m, a4.width - m, a4.height - m)
            k = min(box.width / pm.width, box.height / pm.height)
            w, h = pm.width * k, pm.height * k
            r = fitz.Rect(0, 0, w, h)
            r.x0 = box.x0 + (box.width - w) / 2
            r.y0 = box.y0 + (box.height - h) / 2
            r.x1, r.y1 = r.x0 + w, r.y0 + h
            pg.insert_image(r, pixmap=pm)
        карта.append((os.path.basename(it), _first, res.page_count, "фотокопия"))
        print("  + %s — фотокопией, %d стр." % (os.path.basename(it), len(pages)))
    total = res.page_count
    res.set_metadata({"keywords": MARK, "producer": "mkdoc pack"})
    res.save(out, garbage=3, deflate=True)
    res.close()

    def диапазон(a, b):
        return "%d" % a if a == b else "%d–%d" % (a, b)

    print("\nКарта пакета:")
    lines = []
    for n, (имя, a, b, вид) in enumerate(карта, 1):
        s_ = "%2d. стр. %-9s %s (%s)" % (n, диапазон(a, b), имя, вид)
        print("  " + s_)
        lines.append(s_)
    map_path = os.path.splitext(out)[0] + "_карта.txt"
    open(map_path, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("  карта сохранена: %s" % map_path)

    if opis:
        rows = ["| № | Документ | Страницы |", "|---|---|---|"]
        rows += ["| %d | %s | %s |" % (n, имя, диапазон(a, b)) for n, (имя, a, b, _v) in enumerate(карта, 1)]
        body = "---\ntitle: \"Опись документов пакета\"\n---\n\n" + "\n".join(rows) + \
               "\n\nВсего документов: %d, листов: %d.\n" % (len(карта), total)
        open(opis, "w", encoding="utf-8").write(body)
        print("  опись собрана из фактической сборки: %s → дальше mkdoc build" % opis)

    print()
    ok = check(out, expected=total)
    print("\nMEDIA:" + os.path.abspath(out))
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    b = sp.add_parser("build"); b.add_argument("md"); b.add_argument("--out")
    p = sp.add_parser("pack"); p.add_argument("out"); p.add_argument("items", nargs="+")
    p.add_argument("--опись", dest="opis", metavar="ФАЙЛ.md", help="собрать опись из фактической сборки")
    c = sp.add_parser("check"); c.add_argument("files", nargs="+")
    a = ap.parse_args()
    if a.cmd == "build":
        ok = build(a.md, a.out)
    elif a.cmd == "pack":
        ok = pack(a.out, a.items, a.opis)
    else:
        ok = all([check(f) for f in a.files])
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
