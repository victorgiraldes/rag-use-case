"""Step 1 of the RAG: extract the text of the Brazilian Consumer Protection Code.

Downloads Lei 8.078/1990 (Código de Defesa do Consumidor) from the Planalto
website and writes clean text, one legal provision per line (article, item,
paragraph or section heading).

Outputs:
    data/raw/cdc.html         the page exactly as the server sent it
    data/processed/cdc.txt    the clean text, in UTF-8

Usage:
    uv run src/extract.py
"""

import re
from pathlib import Path

import httpx
from bs4 import BeautifulSoup

URL = "https://www.planalto.gov.br/ccivil_03/leis/l8078compilado.htm"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_PATH = PROJECT_ROOT / "data" / "raw" / "cdc.html"
PROCESSED_PATH = PROJECT_ROOT / "data" / "processed" / "cdc.txt"

# The page does not declare its encoding (neither in the HTTP header nor in a
# <meta> tag). Inspecting the bytes shows it is windows-1252, common on old sites.
SOURCE_ENCODING = "windows-1252"

# Where the law starts, and where it ends (the footer starts at the signing date).
START_MARKER = r"TÍTULO I\b"
END_MARKER = r"Brasília,"

# Amendment notes, e.g. "(Incluído pela Lei nº 14.181, de 2021)".
# They say when the text changed, not what the law says: noise for retrieval.
AMENDMENT_NOTE = re.compile(r"\((?:Incluíd[oa]|Redação dada|Vide|Vigência)[^)]*\)")

# A provision vetoed in full, e.g. "Art. 15. (Vetado)." or "IX - (Vetado);".
# It has no content, so it should not become a vector.
VETOED_ONLY = re.compile(
    r"(?:Art\. \d+(?:-[A-Z])?º?\.?|§ \d+º?\.?|Parágrafo único\.|[IVXLC]+ -|[a-z]\))"
    r"\s*\(vetado\)\s*[.;]?",
    re.IGNORECASE,
)


def download(url: str, dest: Path) -> None:
    """Download the page only once and store the bytes untouched."""
    if dest.exists():
        print(f"Using local copy: {dest}")
        return
    response = httpx.get(
        url,
        headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64)"},
        timeout=60,
        follow_redirects=True,
    )
    response.raise_for_status()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(response.content)
    print(f"Downloaded: {dest}")


def html_to_lines(html: str) -> list[str]:
    """Turn the HTML into a list of lines, one per paragraph."""
    # In HTML, a line break in the source means nothing: the browser renders it
    # as a space. Only <br> and block elements such as <p> break a line.
    html = re.sub(r"\s+", " ", html)
    soup = BeautifulSoup(html, "html.parser")

    for tag in soup(["script", "style"]):
        tag.decompose()
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for block in soup.find_all(["p", "div", "blockquote", "table", "tr"]):
        block.insert_after("\n")

    # split() with no argument also splits on &nbsp; (\xa0), which is not a plain " ".
    lines = [" ".join(line.split()) for line in soup.get_text().split("\n")]
    return [line for line in lines if line]


def first_index(lines: list[str], pattern: str) -> int:
    for i, line in enumerate(lines):
        if re.match(pattern, line):
            return i
    raise ValueError(f"Marker not found: {pattern!r}. Did the page change?")


def clean_line(line: str) -> str:
    # The ordinal indicator is written three ways: "1°" (degree sign),
    # "1º" (ordinal indicator) and "6o" (letter o).
    line = line.replace("°", "º")
    line = re.sub(r"(?<=\d)o\b", "º", line)
    line = AMENDMENT_NOTE.sub("", line)
    return " ".join(line.split())


def main() -> None:
    download(URL, RAW_PATH)
    html = RAW_PATH.read_bytes().decode(SOURCE_ENCODING)
    lines = html_to_lines(html)
    lines = lines[first_index(lines, START_MARKER) : first_index(lines, END_MARKER)]

    kept, vetoed = [], 0
    for line in lines:
        line = clean_line(line)
        if not line:  # the line was only an amendment note
            continue
        if VETOED_ONLY.fullmatch(line):
            vetoed += 1
            continue
        kept.append(line)

    PROCESSED_PATH.parent.mkdir(parents=True, exist_ok=True)
    PROCESSED_PATH.write_text("\n".join(kept) + "\n", encoding="utf-8")
    print(f"Saved {len(kept)} lines to {PROCESSED_PATH} ({vetoed} vetoed provisions removed)")


if __name__ == "__main__":
    main()
