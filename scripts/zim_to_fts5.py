#!/usr/bin/env python3
# /// script
# requires-python = ">=3.13"
# dependencies = ["libzim>=3.7.0"]
# ///
"""Incremental delta ZIM -> SQLite FTS5 indexer using rowid mapping and content_hash."""

from __future__ import annotations

import argparse
import hashlib
import html
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

TAG_RE = re.compile(
    r'<(?:script|style)[^>]*>.*?</(?:script|style)>|<[^>]+>', re.DOTALL | re.IGNORECASE
)
WS_RE = re.compile(r'\s+')


def strip_html(raw: str) -> str:
    text = TAG_RE.sub(' ', raw)
    return WS_RE.sub(' ', html.unescape(text)).strip()


def init_db(conn: sqlite3.Connection) -> None:
    if sqlite3.sqlite_version_info < (3, 43, 0):
        raise RuntimeError('SQLite 3.43+ with FTS5 is required')
    schema = conn.execute(
        "SELECT sql FROM sqlite_schema WHERE name = 'articles_fts'"
    ).fetchone()
    if schema and not re.search(r'\bcontentless_delete\s*=\s*1\b', schema[0], re.I):
        raise RuntimeError(
            'Existing articles_fts lacks contentless_delete=1; '
            'rebuild from the full ZIM into a new database'
        )
    conn.execute('PRAGMA journal_mode=WAL;')
    conn.execute('PRAGMA synchronous=NORMAL;')
    conn.execute('PRAGMA temp_store=MEMORY;')
    conn.execute('PRAGMA cache_size=-131072;')
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS articles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            path TEXT UNIQUE NOT NULL,
            title TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            updated_at INTEGER NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(
            title,
            body,
            content='',
            contentless_delete=1,
            tokenize='unicode61'
        );
        """
    )
    conn.commit()


def index_zim(zim_path: Path, db_path: Path, max_articles: int = 0) -> dict[str, int]:
    if max_articles < 0:
        raise ValueError('max_articles must be nonnegative')
    from libzim.reader import Archive

    t0 = time.perf_counter()
    archive = Archive(str(zim_path))
    with closing(sqlite3.connect(str(db_path))) as conn, conn:
        init_db(conn)

        # Map paths to stable rowids, hashes and titles for O(1) delta detection.
        existing: dict[str, tuple[int, str, str]] = {
            row[0]: (row[1], row[2], row[3])
            for row in conn.execute(
                'SELECT path, id, content_hash, title FROM articles'
            )
        }
        seen_paths: set[str] = set()
        now_ts = int(time.time())

        inserted = updated = unchanged = skipped = 0
        batch_count = 0

        get_entry = (
            getattr(archive, 'get_entry_by_id', None) or archive._get_entry_by_id
        )
        for idx in range(archive.all_entry_count):
            if max_articles and (inserted + updated + unchanged) >= max_articles:
                break
            entry = get_entry(idx)
            if entry.is_redirect:
                continue
            path = entry.path
            if not path.startswith('A/') and '/' in path and not path.endswith('.html'):
                continue
            item = entry.get_item()
            if item.mimetype != 'text/html':
                continue

            raw_bytes = bytes(item.content)
            body = strip_html(raw_bytes.decode('utf-8', errors='ignore'))
            if len(body) < 40:
                skipped += 1
                continue

            title = entry.title or path
            chash = hashlib.blake2b(body.encode('utf-8'), digest_size=16).hexdigest()
            seen_paths.add(path)

            prev = existing.get(path)
            if prev is not None and prev[1] == chash and prev[2] == title:
                unchanged += 1
                continue

            if prev is None:
                cur = conn.execute(
                    'INSERT INTO articles(path, title, content_hash, updated_at) VALUES (?, ?, ?, ?)',
                    (path, title, chash, now_ts),
                )
                rowid = cur.lastrowid
                conn.execute(
                    'INSERT INTO articles_fts(rowid, title, body) VALUES (?, ?, ?)',
                    (rowid, title, body),
                )
                inserted += 1
            else:
                rowid = prev[0]
                conn.execute(
                    'UPDATE articles SET title = ?, content_hash = ?, updated_at = ? WHERE id = ?',
                    (title, chash, now_ts, rowid),
                )
                # contentless_delete=1 lets SQLite remove the old terms by rowid.
                conn.execute('DELETE FROM articles_fts WHERE rowid = ?', (rowid,))
                conn.execute(
                    'INSERT INTO articles_fts(rowid, title, body) VALUES (?, ?, ?)',
                    (rowid, title, body),
                )
                updated += 1

            batch_count += 1
            if batch_count >= 5000:
                conn.commit()
                batch_count = 0
                print(
                    f'[zim-fts] progress inserted={inserted} updated={updated} unchanged={unchanged} ({time.perf_counter() - t0:.1f}s)',
                    flush=True,
                )

        deleted = 0
        if not max_articles:
            for old_path, (rowid, _, _) in existing.items():
                if old_path not in seen_paths:
                    conn.execute('DELETE FROM articles WHERE id = ?', (rowid,))
                    conn.execute('DELETE FROM articles_fts WHERE rowid = ?', (rowid,))
                    deleted += 1

        conn.commit()
    elapsed = round(time.perf_counter() - t0, 1)
    stats = {
        'inserted': inserted,
        'updated': updated,
        'unchanged': unchanged,
        'deleted': deleted,
        'skipped': skipped,
        'elapsed_s': int(elapsed),
    }
    print(f'[zim-fts] done: {stats}', flush=True)
    return stats


def main() -> None:
    p = argparse.ArgumentParser(description='Incremental ZIM to SQLite FTS5 indexer')
    p.add_argument('zim', type=Path)
    p.add_argument('db', type=Path)
    p.add_argument('--max-articles', type=int, default=0)
    args = p.parse_args()
    index_zim(args.zim, args.db, max_articles=args.max_articles)


if __name__ == '__main__':
    main()
