from pathlib import Path
HERE = Path(__file__).resolve().parent
DOCS = HERE.parent.parent / "docs"
from playwright.sync_api import sync_playwright
footer = ('<div style="width:100%;font-size:7px;font-family:Inter,sans-serif;color:#64748b;'
          'padding:0 0.45in;display:flex;justify-content:space-between;">'
          '<span>10-Phone Farm · Quick start</span><span>Full details: Phone Farm Setup Guide (PDF)</span></div>')
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page()
    pg.goto((HERE / "onepager.html").as_uri()); pg.wait_for_timeout(400)
    pg.pdf(path=str(DOCS / "Phone Farm Quick Start.pdf"), format="Letter", print_background=True,
           display_header_footer=True, header_template="<div></div>", footer_template=footer,
           margin={"top": "0.4in", "bottom": "0.42in", "left": "0.45in", "right": "0.45in"})
    b.close()
