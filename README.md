# rag-use-case

A retrieval-augmented generation (RAG) system built step by step, as a learning project. It answers questions about Brazil's Consumer Protection Code (*Código de Defesa do Consumidor*, Lei 8.078/1990) and cites the articles each answer comes from.

It uses no RAG framework on purpose. Each step is a short script you can read, run and inspect on its own.

## How it works

A RAG system has two pipelines:

```
Indexing (once):      extract the law → split it into chunks → embed each chunk → store the vectors in Pinecone
Query (per question): embed the question → retrieve the closest chunks → add them to the prompt → GPT answers, citing articles
```

## Stack

- **Python 3.11**, managed with [uv](https://docs.astral.sh/uv/)
- **Pinecone** as the vector store, with embeddings from Pinecone Inference (`multilingual-e5-large`, 1024 dimensions)
- **OpenAI GPT** to write the answers (from step 5)
- **httpx** and **Beautiful Soup** for extraction, **tokenizers** to count tokens

## Roadmap

| Step | Goal | Status |
|---|---|---|
| 0. Setup | Project, dependencies, API keys | Done |
| 1. Extraction | Download the law and clean it to one provision per line | Done |
| 2. Chunking | One chunk per article, within a 400-token budget | Done |
| 3. Indexing | Embed the chunks and upsert them into Pinecone | Planned |
| 4. Retrieval | Find the articles most relevant to a question | Planned |
| 5. Generation | Answer with GPT, citing the articles used | Planned |
| 6. Evaluation | Measure retrieval and answers against a set of questions | Planned |
| 7. Improvements | Reranking, hybrid search, more laws with metadata filters | Planned |

## Getting started

You only need [uv](https://docs.astral.sh/uv/getting-started/installation/). It installs the right Python version for you.

```bash
git clone https://github.com/victorgiraldes/rag-use-case.git
cd rag-use-case
uv sync
```

Steps 1 and 2 need no API keys. From step 3 on, copy `.env.example` to `.env` and fill in your Pinecone and OpenAI keys. `.env` is listed in `.gitignore`, so it is never committed.

### Step 1: extraction

```bash
uv run src/extract.py
```

Reads `data/raw/cdc.html` and writes `data/processed/cdc.txt`: 520 lines, one provision per line (article, item, paragraph or heading). It removes two kinds of noise:

- amendment notes such as "(Incluído pela Lei nº 14.181, de 2021)", which record the law's history rather than its content;
- provisions vetoed in full, which have no text left.

Both files are in the repo, so this step is optional. If `data/raw/cdc.html` is missing, the script downloads it from the Planalto website. To fetch the current version of the law, delete the file and run the script.

> **Don't open and save `data/raw/cdc.html` in an editor.** The page is encoded in windows-1252 without declaring it, and an editor may save it back as UTF-8, which breaks the extraction. If that happens, delete the file and run the script again.

### Step 2: chunking

```bash
uv run src/chunk.py
```

Groups the 520 lines into 118 articles. Each article keeps the title, chapter and section it belongs to, and its text starts with them. This is Art. 49, shortened:

```
Código de Defesa do Consumidor (Lei 8.078/1990)
TÍTULO I - Dos Direitos do Consumidor > CAPÍTULO VI - Da Proteção Contratual > SEÇÃO I - Disposições Gerais
Art. 49. O consumidor pode desistir do contrato, no prazo de 7 dias a contar de sua assinatura...
Parágrafo único. Se o consumidor exercitar o direito de arrependimento previsto neste artigo...
```

11 articles exceed the 400-token budget. Each of them is split into 2 or 3 parts, and every part repeats the header and the article's opening statement. The 118 articles become 132 chunks. The first run downloads the tokenizer from Hugging Face, which needs no account.

The chunks are written to `data/processed/chunks.jsonl`, one JSON record per line. This is the record for Art. 49, with its text shortened:

```json
{"id": "cdc-art-49-p1", "article": "49", "part": 1, "title": "TÍTULO I - Dos Direitos do Consumidor", "chapter": "CAPÍTULO VI - Da Proteção Contratual", "section": "SEÇÃO I - Disposições Gerais", "text": "Código de Defesa do Consumidor (Lei 8.078/1990)\nTÍTULO I - ..."}
```

- `text` is what gets embedded. The other fields become metadata in step 3, so a search result can say which article it came from.
- The id is `cdc-art-{article}-p{part}`. An article that fits in one chunk has only `-p1`, and Art. 51 has `-p1`, `-p2` and `-p3`.
- An article with no chapter or no section has no `chapter` or `section` key, because Pinecone rejects null metadata.

The file is in the repo, so you can go straight to step 3. Running the script again rewrites it with the same content.

## Design decisions

- **The article is the chunk.** Laws are cited by article, and an article usually holds a single rule. A whole chapter would mix subjects and blur the vector. A single item would lose the sentence that gives it meaning.
- **Every chunk carries its heading path.** The vector only knows what is in the text. Art. 51 is the article on abusive clauses, but its opening sentence never uses the word "abusive". The heading "Das Cláusulas Abusivas" carries that word into the chunk, at a cost of about 38 tokens per chunk.
- **At most 400 tokens per chunk.** `multilingual-e5-large` reads up to 507 tokens and silently drops the rest, and 6 articles are longer than that. Long articles are split into parts. Each part repeats the article's opening statement, the *caput*, so it keeps its context.

  **Known limitation:** the split happens between lines, so a list can end up in a different part from the sentence that introduces it. In Art. 18, items II and III of § 6º land in a part that lacks "§ 6º São impróprios ao uso e consumo:". Splitting between whole paragraphs would fix it.
- **Chunk ids come from the text, not from chance.** Pinecone overwrites a vector when it receives one with an id it already has. Since `cdc-art-49-p1` is always the same chunk, indexing the law again updates the vectors instead of adding duplicates. Random ids, such as UUIDs, would add a new copy of every chunk on each run.

## Project layout

```
src/extract.py               step 1: download and clean the law
src/chunk.py                 step 2: split it into chunks
data/raw/cdc.html            the page exactly as downloaded
data/processed/cdc.txt       the clean text, one provision per line
data/processed/chunks.jsonl  the chunks, one JSON record per line
.env.example                 the API keys needed from step 3 on
```

## Source

The text is Lei nº 8.078, de 11 de setembro de 1990, in the compiled version from the [Planalto website](https://www.planalto.gov.br/ccivil_03/leis/l8078compilado.htm), downloaded on 2026-12-01. Brazilian law texts are not protected by copyright (Lei 9.610/1998, art. 8º, IV).
