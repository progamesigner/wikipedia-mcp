# Wikipedia MCP Server

A Model Context Protocol server that provides capabilities to query Wikipedia. This server enables LLMs to get information from Wikipedia.

## Available Tools

- `search` - Search `keyword` on Wikipedia.
  - Required arguments:
    - `keyword` (string): The search keyword
    - `language` (string): The language

- `fetch` - Fetch Wikipedia page content.
  - Required arguments:
    - `id` (integer): The pade ID
    - `language` (string): The language

## Installation

### Using uv (recommended)

When using [`uv`](https://docs.astral.sh/uv/) no specific installation is needed. We will
use [`uvx`](https://docs.astral.sh/uv/guides/tools/) to directly run *wikipedia-mcp*.

### Using PIP

Alternatively you can install `wikipedia-mcp` via pip:

```bash
pip install wikipedia-mcp-server
```

After installation, you can run it as a script using:

```bash
python -m wikipedia_mcp
```

## Configurations

### Using uvx
```json
{
  "mcpServers": {
    "wikipedia-mcp": {
      "command": "uvx",
      "args": [
        "wikipedia-mcp-server@latest"
      ]
    }
  }
}
```

### Using docker
```json
{
  "mcpServers": {
    "wikipedia-mcp": {
      "command": "docker",
      "args": [
        "run",
        "-i",
        "--rm",
        "ghcr.io/progamesigner/wikipedia-mcp:latest"
      ]
    }
  }
}
```

Each push to `main` publishes only `sha-<short>`, using the first seven characters of the commit SHA.
Git tag `v1.2.3` must match the Python version and a successful `main` publish for the same commit.
The release verifies the full OCI revision and promotes that digest to `1.2.3`, `1.2`, `1`, and `latest`.
Major-zero releases omit the major alias. PyPI publishing follows the verified promotion.
Prereleases get only their exact version tag, without the leading `v`.

### Using pip installation
```json
{
  "mcpServers": {
    "wikipedia-mcp": {
      "command": "python",
      "args": [
        "-m",
        "wikipedia_mcp"
      ]
    }
  }
}
```

## Build

Docker build:

```bash
docker build -t wikipedia-mcp .
```

## Offline ZIM search index

Build or incrementally update a SQLite FTS5 index from a complete ZIM archive:

```bash
uv run scripts/zim_to_fts5.py wikipedia.zim wikipedia.db
```

The script requires Python 3.13+ and SQLite 3.43+ with FTS5. Its PEP 723 metadata
installs `libzim` separately from the MCP server's runtime dependencies. Each run
inserts new articles, updates changed titles or bodies, and removes articles absent
from the archive. `--max-articles N` limits a sample run and disables deletion.

The index uses `contentless_delete=1`. Databases created by the older script without
this option must be rebuilt from the full ZIM into a new database. Search rowids
with `SELECT rowid FROM articles_fts WHERE articles_fts MATCH 'query'` and join
`articles.id` to retrieve paths and titles; article bodies are not stored.
