"""Server-generated, fictional Windows test material."""
import io

def _jpeg(image):
    output = io.BytesIO()
    image.save(output, format="JPEG", quality=90)
    return output.getvalue()

def desktop_screen():
    """A fictitious Windows screen (the desktop test): taskbar, a notes window with a title bar, a menu, a text area,
    a «Guardar» dialog with two buttons and a checkbox. Unaccented text (see document_page)."""
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (1600, 900), (40, 90, 140))
    draw = ImageDraw.Draw(image)
    font, small, big = ImageFont.load_default(size=22), ImageFont.load_default(size=18), ImageFont.load_default(size=26)
    draw.rectangle((0, 852, 1600, 900), fill=(32, 32, 36))
    draw.rounded_rectangle((12, 860, 120, 892), radius=6, fill=(60, 60, 66))
    draw.text((30, 864), "Inicio", font=small, fill=(240, 240, 240))
    draw.text((1460, 864), "10:42", font=small, fill=(240, 240, 240))
    draw.rectangle((160, 80, 1240, 780), fill=(255, 255, 255), outline=(120, 120, 120), width=2)
    draw.rectangle((160, 80, 1240, 124), fill=(230, 230, 235))
    draw.text((180, 90), "Notas de la reunion - Bloc de notas", font=font, fill=(20, 20, 20))
    for index, label in enumerate(("_", "[]", "X")):
        draw.text((1130 + index * 40, 88), label, font=font, fill=(20, 20, 20))
    for index, label in enumerate(("Archivo", "Editar", "Ver", "Ayuda")):
        draw.text((180 + index * 110, 134), label, font=small, fill=(30, 30, 30))
    draw.line((160, 164, 1240, 164), fill=(210, 210, 210), width=1)
    for row, line in enumerate(("Reunion del lunes", "- Revisar el presupuesto del proyecto", "- Enviar el informe a Carla",
                                "- Proxima reunion: jueves a las 15:00")):
        draw.text((190, 190 + row * 40), line, font=font, fill=(25, 25, 25))
    draw.rectangle((520, 380, 1100, 640), fill=(248, 248, 250), outline=(90, 90, 90), width=2)
    draw.text((545, 400), "Guardar cambios", font=big, fill=(20, 20, 20))
    draw.text((545, 450), "Quieres guardar los cambios en Notas de la reunion?", font=small, fill=(30, 30, 30))
    draw.rectangle((545, 500, 569, 524), outline=(60, 60, 60), width=2)
    draw.text((582, 500), "No volver a preguntar", font=small, fill=(30, 30, 30))
    draw.rounded_rectangle((760, 570, 900, 616), radius=6, fill=(0, 95, 184))
    draw.text((792, 580), "Guardar", font=font, fill=(255, 255, 255))
    draw.rounded_rectangle((920, 570, 1070, 616), radius=6, fill=(255, 255, 255), outline=(90, 90, 90), width=2)
    draw.text((945, 580), "No guardar", font=font, fill=(20, 20, 20))
    return _jpeg(image)

def _pdf_text(value):
    """A PDF literal string in WinAnsi (Helvetica's encoding), which covers Spanish accents."""
    escaped = value.encode("cp1252").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
    return b"(" + escaped + b")"

def _pdf_title(value):
    """A PDF text string in UTF-16 with its byte-order mark (outline titles and metadata)."""
    return b"<FEFF" + value.encode("utf-16-be").hex().upper().encode() + b">"

def _pdf(pages, outline, title):
    """A small PDF written by hand: [pages] are content streams, [outline] (title, page index) the bookmarks."""
    count = len(pages)
    page_ids = [5 + 2 * i for i in range(count)]
    outline_root = 5 + 2 * count
    items = list(range(outline_root + 1, outline_root + 1 + len(outline)))
    info = outline_root + len(outline) + 1
    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R /Outlines %d 0 R /PageMode /UseOutlines >>" % outline_root,
        2: b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % i for i in page_ids) + b"] /Count %d >>" % count,
        3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        4: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
        outline_root: b"<< /Type /Outlines /First %d 0 R /Last %d 0 R /Count %d >>" % (items[0], items[-1], len(items)),
        info: b"<< /Title " + _pdf_title(title) + b" /Producer (AINGEL synthetic fixture) >>",
    }
    for index, stream in enumerate(pages):
        page, content = page_ids[index], page_ids[index] + 1
        objects[page] = (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents %d 0 R "
                         b"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> >>" % content)
        objects[content] = b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream"
    for position, (label, page_index) in enumerate(outline):
        links = b""
        if position > 0:
            links += b" /Prev %d 0 R" % items[position - 1]
        if position < len(items) - 1:
            links += b" /Next %d 0 R" % items[position + 1]
        objects[items[position]] = (b"<< /Title " + _pdf_title(label) + b" /Parent %d 0 R" % outline_root + links
                                    + b" /Dest [%d 0 R /Fit] >>" % page_ids[page_index])
    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = {}
    for number in sorted(objects):
        offsets[number] = len(output)
        output += b"%d 0 obj\n" % number + objects[number] + b"\nendobj\n"
    xref = len(output)
    output += b"xref\n0 %d\n0000000000 65535 f \n" % (info + 1)
    for number in range(1, info + 1):
        output += b"%010d 00000 n \n" % offsets[number]
    output += b"trailer\n<< /Size %d /Root 1 0 R /Info %d 0 R >>\nstartxref\n%d\n" % (info + 1, info, xref) + b"%%EOF\n"
    return bytes(output)

def _lines(font, size, x, y, lines):
    """Text lines from (x, y) downwards, in points."""
    body = b"0 g BT /%s %d Tf %d TL %d %d Td " % (font.encode(), size, round(size * 1.45), x, y)
    return body + b" T* ".join(_pdf_text(line) + b" Tj" for line in lines) + b" ET\n"

def book_pdf():
    """A fictitious book: a title page with a contents list and three chapters, the second with a bar chart. The
    first chapter splits «jardín» across two lines with a hyphen (the reader must join it)."""
    def footer(number):
        return _lines("F1", 10, 290, 40, [str(number)])

    cover = (_lines("F2", 28, 72, 720, ["El jardín de Rosa"])
             + _lines("F1", 14, 72, 685, ["Un libro ficticio para las pruebas de AINGEL"])
             + _lines("F2", 16, 72, 600, ["Índice"])
             + _lines("F1", 13, 72, 570, ["Capítulo 1. La casa ........ 2", "Capítulo 2. El patio ........ 3",
                                          "Capítulo 3. La fuente ........ 4"])
             + footer(1))
    first = (_lines("F2", 20, 72, 760, ["Capítulo 1. La casa"])
             + _lines("F1", 13, 72, 720, [
                 "La casa de Rosa estaba al final de la calle, junto a un parque con dos",
                 "limoneros grandes. Antes de ir al mercado, Rosa regaba las plantas del jar-",
                 "dín y saludaba a los vecinos de la esquina.",
                 "",
                 "Las ventanas eran azules y la puerta, de madera clara, crujía un poco al abrirse.",
             ])
             + footer(2))
    axes = b"0 0 0 RG 1 w 100 470 m 520 470 l S 100 470 m 100 650 l S\n"
    bars = b"0.16 0.43 0.75 rg " + b" ".join(
        b"%d 470 50 %d re f" % (110 + i * 80, height) for i, height in enumerate((80, 120, 100, 160, 140))) + b"\n"
    second = (_lines("F2", 20, 72, 760, ["Capítulo 2. El patio"])
              + _lines("F1", 13, 72, 720, [
                  "En el patio había macetas con geranios rojos y una mesa pequeña.",
                  "Rosa anotaba cuántos vasos de agua tomaba cada semana.",
              ])
              + axes + bars
              + b"".join(_lines("F1", 11, 127 + i * 80, 452, [f"S{i + 1}"]) for i in range(5))
              + _lines("F1", 12, 100, 420, ["Figura 1. Vasos de agua por semana (4, 6, 5, 8 y 7)."])
              + footer(3))
    third = (_lines("F2", 20, 72, 760, ["Capítulo 3. La fuente"])
             + _lines("F1", 13, 72, 720, [
                 "En el centro del patio estaba una fuente redonda.",
                 "Los vecinos contaban que el agua sonaba como lluvia y que por eso",
                 "los gorriones llegaban temprano.",
             ])
             + footer(4))
    return _pdf([cover, first, second, third],
                [("Capítulo 1. La casa", 1), ("Capítulo 2. El patio", 2), ("Capítulo 3. La fuente", 3)],
                "El jardín de Rosa")

def scanned_pdf():
    """Two pages that are only pictures, as a scanner makes them: the book page and the bar chart, no text layer."""
    from PIL import Image

    pages = [Image.open(io.BytesIO(maker())).convert("RGB") for maker in (document_page, bar_chart)]
    output = io.BytesIO()
    pages[0].save(output, format="PDF", save_all=True, append_images=pages[1:], resolution=150)
    return output.getvalue()


def document_page():
    """A page of a fictitious book: chapter title, two paragraphs and a page number."""
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (900, 1200), (252, 251, 246))
    draw = ImageDraw.Draw(image)
    title, body = ImageFont.load_default(size=44), ImageFont.load_default(size=30)
    # Only unaccented words: Pillow's built-in font has no accented glyphs, and a missing glyph would read as noise.
    draw.text((90, 90), "Parte 3. La casa de Rosa", font=title, fill=(20, 20, 20))
    lines = [
        "La casa de Rosa estaba al final de la calle,",
        "junto a un parque con dos limoneros grandes.",
        "Antes de ir al mercado, Rosa regaba las plantas",
        "y saludaba a los vecinos de la esquina.",
        "",
        "En el centro del patio estaba una fuente redonda.",
        "Los vecinos contaban que el agua sonaba como",
        "lluvia y que por eso los gorriones llegaban temprano.",
    ]
    for row, line in enumerate(lines):
        draw.text((90, 200 + row * 52), line, font=body, fill=(30, 30, 30))
    draw.text((430, 1110), "42", font=body, fill=(60, 60, 60))
    return _jpeg(image)


def bar_chart():
    """A bar chart with a title, labelled axes and five values (S1 4, S2 6, S3 5, S4 8, S5 7), unaccented text."""
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (900, 650), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    font, small = ImageFont.load_default(size=32), ImageFont.load_default(size=24)
    draw.text((180, 30), "Vasos de agua en cinco semanas", font=font, fill=(20, 20, 20))
    draw.line((120, 560, 840, 560), fill=(30, 30, 30), width=3)
    draw.line((120, 100, 120, 560), fill=(30, 30, 30), width=3)
    for value in range(0, 11, 2):
        y = 560 - value * 42
        draw.text((80, y - 12), str(value), font=small, fill=(30, 30, 30))
        draw.line((115, y, 840, y), fill=(225, 225, 225), width=1)
    for index, (day, value) in enumerate((("S1", 4), ("S2", 6), ("S3", 5), ("S4", 8), ("S5", 7))):
        x = 160 + index * 135
        draw.rectangle((x, 560 - value * 42, x + 80, 559), fill=(40, 110, 190))
        draw.text((x + 22, 575), day, font=small, fill=(30, 30, 30))
    return _jpeg(image)
