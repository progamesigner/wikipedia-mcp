import importlib.util
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def indexer(monkeypatch):
    entries = []
    archive = SimpleNamespace(
        get_entry_by_id=lambda index: entries[index],
    )

    def open_archive(path):
        archive.all_entry_count = len(entries)
        return archive

    monkeypatch.setitem(
        sys.modules, 'libzim.reader', SimpleNamespace(Archive=open_archive)
    )
    script = Path(__file__).parents[1] / 'scripts' / 'zim_to_fts5.py'
    spec = importlib.util.spec_from_file_location('zim_to_fts5', script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, entries


def article(path='A/Test', title='Original', word='kiwifruit'):
    item = SimpleNamespace(
        mimetype='text/html',
        content=f'<p>{word} is a searchable article with enough text for indexing.</p>'.encode(),
    )
    return SimpleNamespace(
        path=path, title=title, is_redirect=False, get_item=lambda: item
    )


def search(db, query):
    with sqlite3.connect(db) as conn:
        return conn.execute(
            'SELECT rowid FROM articles_fts WHERE articles_fts MATCH ?', (query,)
        ).fetchall()


def test_insert_and_unchanged(indexer, tmp_path):
    module, entries = indexer
    db = tmp_path / 'index.db'
    entries.append(article())
    stats = module.index_zim(Path('first.zim'), db)
    assert stats['inserted'] == 1
    assert search(db, 'body:kiwifruit') == [(1,)]
    assert search(db, 'title:Original') == [(1,)]
    with sqlite3.connect(db) as conn:
        before = conn.execute('SELECT * FROM articles').fetchall()
    stats = module.index_zim(Path('first.zim'), db)
    assert stats['unchanged'] == 1
    assert stats['inserted'] == stats['updated'] == stats['deleted'] == 0
    with sqlite3.connect(db) as conn:
        assert conn.execute('SELECT * FROM articles').fetchall() == before
    assert search(db, 'kiwifruit') == [(1,)]


def test_update_removes_old_terms_and_preserves_rowid(indexer, tmp_path):
    module, entries = indexer
    db = tmp_path / 'index.db'
    entries.append(article())
    module.index_zim(Path('first.zim'), db)
    entries[0] = article(title='Replacement', word='dragonfruit')
    stats = module.index_zim(Path('second.zim'), db)
    assert stats['updated'] == 1
    assert search(db, 'kiwifruit OR Original') == []
    assert search(db, 'body:dragonfruit AND title:Replacement') == [(1,)]
    with sqlite3.connect(db) as conn:
        assert conn.execute('SELECT id, title FROM articles').fetchall() == [
            (1, 'Replacement')
        ]


def test_delete_removes_metadata_and_search_terms(indexer, tmp_path):
    module, entries = indexer
    db = tmp_path / 'index.db'
    entries.extend([article(), article('A/Keep', 'Survivor', 'dragonfruit')])
    module.index_zim(Path('first.zim'), db)
    entries.pop(0)
    stats = module.index_zim(Path('second.zim'), db)
    assert stats['deleted'] == 1
    assert stats['unchanged'] == 1
    assert search(db, 'kiwifruit OR Original') == []
    assert search(db, 'dragonfruit') == [(2,)]
    with sqlite3.connect(db) as conn:
        assert conn.execute('SELECT path FROM articles').fetchall() == [('A/Keep',)]
        assert conn.execute('SELECT rowid FROM articles_fts').fetchall() == [(2,)]


def test_title_only_update(indexer, tmp_path):
    module, entries = indexer
    db = tmp_path / 'index.db'
    entries.append(article())
    module.index_zim(Path('first.zim'), db)
    entries[0].title = 'Renamed'
    assert module.index_zim(Path('second.zim'), db)['updated'] == 1
    assert search(db, 'title:Original') == []
    assert search(db, 'title:Renamed AND body:kiwifruit') == [(1,)]


def test_limited_run_never_deletes_unseen_articles(indexer, tmp_path):
    module, entries = indexer
    db = tmp_path / 'index.db'
    entries.extend([article(), article('A/Keep', 'Survivor', 'dragonfruit')])
    module.index_zim(Path('first.zim'), db)
    entries.pop()
    stats = module.index_zim(Path('sample.zim'), db, max_articles=1)
    assert stats['deleted'] == 0
    assert search(db, 'dragonfruit') == [(2,)]


def test_filters_and_html_cleanup(indexer, tmp_path):
    module, entries = indexer
    db = tmp_path / 'index.db'
    redirect = article('A/Redirect')
    redirect.is_redirect = True
    image = article('A/Image')
    image.get_item().mimetype = 'image/png'
    short = article('A/Short')
    short.get_item().content = b'<p>tiny</p>'
    entries.extend([redirect, image, short, article('I/resource'), article()])
    stats = module.index_zim(Path('first.zim'), db)
    assert stats['inserted'] == stats['skipped'] == 1
    assert (
        module.strip_html(
            '<style>hidden</style><p>A &amp; B</p><script>hidden</script>\n C'
        )
        == 'A & B C'
    )
    assert search(db, 'kiwifruit') == [(1,)]


def test_legacy_archive_entry_api(indexer, tmp_path):
    module, entries = indexer
    entries.append(article())
    archive = SimpleNamespace(
        all_entry_count=1, _get_entry_by_id=lambda index: entries[index]
    )
    sys.modules['libzim.reader'].Archive = lambda path: archive
    db = tmp_path / 'index.db'
    assert module.index_zim(Path('first.zim'), db)['inserted'] == 1
    assert search(db, 'kiwifruit') == [(1,)]


def test_legacy_database_requires_rebuild_without_mutation(indexer, tmp_path):
    module, entries = indexer
    entries.append(article())
    db = tmp_path / 'legacy.db'
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE VIRTUAL TABLE articles_fts USING fts5(title, body, content='')"
        )
        conn.execute(
            "INSERT INTO articles_fts(rowid, title, body) VALUES (1, 'Legacy', 'kiwifruit')"
        )
    with pytest.raises(RuntimeError, match='rebuild.*new database'):
        module.index_zim(Path('first.zim'), db)
    assert search(db, 'kiwifruit') == [(1,)]
    with sqlite3.connect(db) as conn:
        assert (
            conn.execute(
                "SELECT name FROM sqlite_schema WHERE name = 'articles'"
            ).fetchall()
            == []
        )


def test_old_sqlite_requires_upgrade(indexer, monkeypatch):
    module, _ = indexer
    monkeypatch.setattr(sqlite3, 'sqlite_version_info', (3, 42, 0))
    with sqlite3.connect(':memory:') as conn:
        with pytest.raises(RuntimeError, match=r'SQLite 3\.43\+'):
            module.init_db(conn)


def test_negative_limit_rejected(indexer, tmp_path):
    module, _ = indexer
    db = tmp_path / 'index.db'
    with pytest.raises(ValueError, match='nonnegative'):
        module.index_zim(Path('first.zim'), db, max_articles=-1)
    assert not db.exists()


def test_failed_batch_rolls_back_and_can_be_retried(indexer, tmp_path):
    module, entries = indexer
    db = tmp_path / 'index.db'
    broken = article('A/Broken')

    def fail():
        raise OSError('cannot read entry')

    broken.get_item = fail
    entries.extend([article(), broken])
    with pytest.raises(OSError, match='cannot read entry'):
        module.index_zim(Path('first.zim'), db)
    assert search(db, 'kiwifruit') == []
    with sqlite3.connect(db) as conn:
        assert conn.execute('SELECT * FROM articles').fetchall() == []
    entries.pop()
    assert module.index_zim(Path('retry.zim'), db)['inserted'] == 1
    assert search(db, 'kiwifruit') == [(1,)]
