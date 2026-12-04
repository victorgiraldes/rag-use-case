"""Step 2 of the RAG: split the clean text of the CDC into chunks.

The unit of a chunk is the article. Titles, chapters and sections are not
chunks: they are the context an article lives in, so every article carries
the headings that were open when it started.

Input:
    data/processed/cdc.txt    one provision per line (output of step 1)

Usage:
    uv run src/chunk.py
"""

import json
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

from tokenizers import Tokenizer

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PROCESSED_PATH = PROJECT_ROOT / "data" / "processed" / "cdc.txt"
CHUNKS_PATH = PROJECT_ROOT / "data" / "processed" / "chunks.jsonl"

# First line of every chunk. It tells the retriever and the LLM which law the
# text belongs to, which matters once more laws are indexed.
LAW_NAME = "Código de Defesa do Consumidor (Lei 8.078/1990)"

# A heading takes two lines: the label ("CAPÍTULO VI") and then its name
# ("Da Proteção Contratual").
HEADING = re.compile(r"(TÍTULO|CAPÍTULO|SEÇÃO) [IVXLC]+\b")

# The start of an article: "Art. 1º", "Art. 10.", "Art. 54-A.".
# re.match only looks at the start of the line, so the articles of other laws
# quoted inside Arts. 110-117 (which start with a quote mark) do not match.
ARTICLE = re.compile(r"Art\. (\d+(?:-[A-Z])?)")

# Loaded once: from_pretrained reads the file and calls the Hugging Face Hub every time.
TOKENIZER = Tokenizer.from_pretrained("intfloat/multilingual-e5-large")

# Max tokens per chunk. The model reads at most 507 tokens and silently drops
# the rest; 400 leaves a safety margin and keeps each chunk focused.
TOKENS_BUDGET = 400


@dataclass
class Article:
    number: str  # "49", "54-A"
    title: str | None  # "TÍTULO I - Dos Direitos do Consumidor"
    chapter: str | None  # None when the title has no chapters (e.g. Título II)
    section: str | None  # None when the chapter has no sections
    lines: list[str] = field(default_factory=list)  # caput, items, paragraphs


def parse_articles(lines: list[str]) -> list[Article]:
    """Group the lines into articles, each tagged with its headings."""
    articles: list[Article] = []
    title = chapter = section = None
    current: Article | None = None

    rows = iter(lines)
    for line in rows:
        heading = HEADING.match(line)
        if heading:
            # next() takes the following line out of the same iterator, so the
            # for loop will not see the heading's name line again.
            label = f"{line} - {next(rows)}"
            level = heading.group(1)
            # Opening a heading closes every heading below it: a new chapter
            # ends the previous section, a new title ends chapter and section.
            if level == "TÍTULO":
                title, chapter, section = label, None, None
            elif level == "CAPÍTULO":
                chapter, section = label, None
            else:
                section = label
            current = None
            continue

        article = ARTICLE.match(line)
        if article:
            current = Article(article.group(1), title, chapter, section, [line])
            articles.append(current)
        elif current is not None:
            current.lines.append(line)  # an item, paragraph or quoted text
        else:
            raise ValueError(f"Line outside any article: {line!r}")

    return articles


def article_text(article: Article) -> str:
    """Build the text to embed: law name, heading path, then the article lines."""
    # Drop the levels this article does not have (e.g. Título II has no chapters).
    # join() only puts the separator between items, so none is left dangling.
    levels = [article.title, article.chapter, article.section]
    heading_path = " > ".join(level for level in levels if level)
    return "\n".join([LAW_NAME, heading_path, *article.lines])


def count_tokens(text: str) -> int:
    return len(TOKENIZER.encode("passage: " + text).ids)


def split_article(article: Article) -> list[str]:
    """Return the chunk texts of an article: one or several parts if it is too long"""

    article_as_text = article_text(article)
    count = count_tokens(article_as_text)

    if count <= TOKENS_BUDGET:
        return [article_as_text]

    caput = article.lines[0]
    rest = article.lines[1:]

    parts = []
    current = []

    for line in rest:
        candidate = article_text(replace(article, lines=[caput, *current, line]))

        if count_tokens(candidate) <= TOKENS_BUDGET:
            current.append(line)
        else:
            parts.append(article_text(replace(article, lines=[caput, *current])))
            current = [line]

    parts.append(article_text(replace(article, lines=[caput, *current])))

    return parts


def build_records(article: Article) -> list[dict]:
    """Return one record per chunk of the article, ready to be saved as JSON"""
    parts = split_article(article)
    records = []

    for i, text in enumerate(parts, start=1):
        chunk_id = f"cdc-art-{article.number}-p{i}"

        record = {
            "id": chunk_id,
            "article": article.number,
            "part": i,
            "title": article.title,
            "chapter": article.chapter,
            "section": article.section,
            "text": text,
        }

        # Pinecone rejects null metadata: drop the keys that have no value.
        record = {key: value for key, value in record.items() if value is not None}
        records.append(record)

    return records


def main() -> None:
    lines = PROCESSED_PATH.read_text(encoding="utf-8").splitlines()
    articles = parse_articles(lines)

    with open(CHUNKS_PATH, "w", encoding="utf-8") as f:
        for article in articles:
            for record in build_records(article):
                f.write(json.dumps(record, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
