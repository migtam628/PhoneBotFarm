from pathlib import Path
HERE = Path(__file__).resolve().parent
DOCS = HERE.parent.parent / "docs"
from playwright.sync_api import sync_playwright
footer = ('<div style="width:100%;font-size:7.5px;font-family:Inter,sans-serif;color:#64748b;'
          'padding:0 0.6in;display:flex;justify-content:space-between;">'
          '<span>One Public IP per Phone · Companion guide</span>'
          '<span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>')
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page()
    pg.goto((HERE / "ipguide.html").as_uri())
    pg.wait_for_timeout(500)
    pg.pdf(path=str(DOCS / "Public IP per Phone Guide.pdf"), format="Letter", print_background=True,
           display_header_footer=True, header_template="<div></div>", footer_template=footer,
           margin={"top": "0.55in", "bottom": "0.6in", "left": "0.6in", "right": "0.6in"})
    b.close()
