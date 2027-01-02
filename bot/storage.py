"""Archivio su SQLite: post generati, regole date in chat, CTA usate (base per le statistiche future)."""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from . import config

_lock = threading.Lock()
_conns: dict[str, sqlite3.Connection] = {}      # un archivio per pagina (cartella dati della pagina)


def _db() -> sqlite3.Connection:
    key = str(config.DATA_DIR)
    _conn = _conns.get(key)
    if _conn is None:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(config.DATA_DIR / "bot.db", check_same_thread=False)
        _conns[key] = _conn
        _conn.row_factory = sqlite3.Row
        _conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER, user_id INTEGER,
                source_url TEXT, source_owner TEXT,
                post_json TEXT, slide_paths TEXT,
                created_at TEXT, updated_at TEXT
            );
            CREATE TABLE IF NOT EXISTS rules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                text TEXT, user_id INTEGER, created_at TEXT, active INTEGER DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS cta_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id INTEGER, tipo TEXT, manuale TEXT, testo TEXT, created_at TEXT
            );
            CREATE TABLE IF NOT EXISTS post_stats (
                url TEXT PRIMARY KEY, owner TEXT, engagement REAL, published_at TEXT, updated_at TEXT
            );
            CREATE TABLE IF NOT EXISTS rankings (
                id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, data TEXT
            );
            CREATE TABLE IF NOT EXISTS in_corso (
                id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER, descrizione TEXT, creato TEXT
            );
            CREATE TABLE IF NOT EXISTS diag (
                id INTEGER PRIMARY KEY AUTOINCREMENT, tipo TEXT, job_id INTEGER, dati TEXT, creato TEXT
            );
            CREATE TABLE IF NOT EXISTS messages (
                chat_id INTEGER, message_id INTEGER, job_id INTEGER,
                PRIMARY KEY (chat_id, message_id)
            );
            """
        )
    return _conn


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------- post generati ----------------

def save_job(chat_id: int, user_id: int, source_url: str, owner: str,
             post: dict, slide_paths: list[Path]) -> int:
    with _lock:
        cur = _db().execute(
            "INSERT INTO jobs (chat_id, user_id, source_url, source_owner, post_json, slide_paths, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (chat_id, user_id, source_url, owner, json.dumps(post, ensure_ascii=False),
             json.dumps([str(p) for p in slide_paths]), _now(), _now()),
        )
        job_id = cur.lastrowid
        cta = post.get("cta") or {}
        _db().execute(
            "INSERT INTO cta_log (job_id, tipo, manuale, testo, created_at) VALUES (?,?,?,?,?)",
            (job_id, cta.get("tipo"), cta.get("manuale"), cta.get("frase"), _now()),
        )
        _db().commit()
        return job_id


def update_job(job_id: int, post: dict, slide_paths: list[Path]) -> None:
    with _lock:
        _db().execute(
            "UPDATE jobs SET post_json=?, slide_paths=?, updated_at=? WHERE id=?",
            (json.dumps(post, ensure_ascii=False), json.dumps([str(p) for p in slide_paths]), _now(), job_id),
        )
        _db().commit()


def get_job(job_id: int) -> dict | None:
    with _lock:
        row = _db().execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    return _row_to_job(row)


def last_job(chat_id: int) -> dict | None:
    """L'ultimo post mandato in questa chat (link manuale o report)."""
    with _lock:
        row = _db().execute(
            "SELECT job_id FROM messages WHERE chat_id=? ORDER BY message_id DESC LIMIT 1", (chat_id,)
        ).fetchone()
    return get_job(row["job_id"]) if row else None


def processed_urls(urls: list[str]) -> set[str]:
    """Quali di questi post sono già stati lavorati (per non riproporli nel report)."""
    if not urls:
        return set()
    with _lock:
        rows = _db().execute(
            f"SELECT source_url FROM jobs WHERE source_url IN ({','.join('?' * len(urls))})", urls
        ).fetchall()
    return {r["source_url"] for r in rows}


def _row_to_job(row) -> dict | None:
    if not row:
        return None
    return {
        "id": row["id"],
        "source_url": row["source_url"],
        "source_owner": row["source_owner"],
        "chat_id": row["chat_id"],
        "user_id": row["user_id"],
        "post": json.loads(row["post_json"]),
        "slide_paths": [Path(p) for p in json.loads(row["slide_paths"])],
    }


def recent_cta(n: int = 12) -> list[str]:
    """Tipi di CTA (manuale/segui) degli ultimi post di questa pagina, dal più recente."""
    with _lock:
        rows = _db().execute("SELECT post_json FROM jobs ORDER BY id DESC LIMIT ?", (n,)).fetchall()
    out = []
    for r in rows:
        t = (json.loads(r["post_json"]).get("cta") or {}).get("tipo")
        if t in ("manuale", "segui"):
            out.append(t)
    return out


def recent_style(n: int = 6) -> dict:
    """Hook e autori usati negli ultimi post, per non ripetersi."""
    with _lock:
        rows = _db().execute("SELECT post_json FROM jobs ORDER BY id DESC LIMIT ?", (n,)).fetchall()
    hooks, authors = [], []
    for r in rows:
        p = json.loads(r["post_json"])
        if p.get("tipo_hook"):
            hooks.append(p["tipo_hook"])
        authors.extend(p.get("autori_citati") or [])
    return {"hook": hooks, "autori": list(dict.fromkeys(authors))}


# ---------------- collegamento messaggi -> post (per rispondere a un post preciso) ----------------

def link_message(chat_id: int, message_id: int, job_id: int) -> None:
    with _lock:
        _db().execute("INSERT OR REPLACE INTO messages VALUES (?,?,?)", (chat_id, message_id, job_id))
        _db().commit()


def job_for_message(chat_id: int, message_id: int) -> int | None:
    with _lock:
        row = _db().execute(
            "SELECT job_id FROM messages WHERE chat_id=? AND message_id=?", (chat_id, message_id)
        ).fetchone()
    return row["job_id"] if row else None


# ---------------- regole date in chat ----------------

def add_rule(text: str, user_id: int) -> int:
    with _lock:
        cur = _db().execute(
            "INSERT INTO rules (text, user_id, created_at) VALUES (?,?,?)", (text, user_id, _now())
        )
        _db().commit()
        return cur.lastrowid


def list_rules() -> list[dict]:
    with _lock:
        rows = _db().execute("SELECT id, text FROM rules WHERE active=1 ORDER BY id").fetchall()
    return [{"id": r["id"], "text": r["text"]} for r in rows]


def remove_rule(rule_id: int) -> bool:
    with _lock:
        cur = _db().execute("UPDATE rules SET active=0 WHERE id=? AND active=1", (rule_id,))
        _db().commit()
        return cur.rowcount > 0


# ---------------------------------------------------------------- statistiche per la media storica

def save_post_stats(rows: list[tuple[str, str, float, str]]) -> None:
    """rows = (url, owner, engagement, published_at). Aggiorna i numeri se il post è già noto."""
    with _lock:
        _db().executemany(
            "INSERT INTO post_stats (url, owner, engagement, published_at, updated_at) VALUES (?,?,?,?,?) "
            "ON CONFLICT(url) DO UPDATE SET engagement=excluded.engagement, updated_at=excluded.updated_at",
            [(u, o, e, ts, _now()) for u, o, e, ts in rows],
        )
        _db().commit()


def page_engagements(owner: str, since_iso: str, exclude_after_iso: str) -> list[float]:
    """Rendimento dei post di una pagina pubblicati tra since e exclude_after (i post troppo
    recenti non hanno ancora finito di raccogliere interazioni e abbasserebbero la media)."""
    with _lock:
        rows = _db().execute(
            "SELECT engagement FROM post_stats WHERE owner=? AND published_at>=? AND published_at<?",
            (owner, since_iso, exclude_after_iso),
        ).fetchall()
    return [r["engagement"] for r in rows]


def page_engagements_giovani(owner: str, since_iso: str, max_ore: float = 72) -> list[tuple[float, float]]:
    """(rendimento, età del post in ore quando è stato letto) dei post di una pagina letti quando erano ancora
    giovani: servono a confrontare un post nuovo con post della stessa età, non con post già maturi."""
    with _lock:
        rows = _db().execute(
            "SELECT engagement, (julianday(updated_at) - julianday(published_at)) * 24 AS eta FROM post_stats "
            "WHERE owner=? AND published_at>=?", (owner, since_iso)).fetchall()
    return [(float(r["engagement"]), float(r["eta"])) for r in rows
            if r["eta"] is not None and 0.5 <= float(r["eta"]) <= max_ore]


def owner_stats() -> dict[str, list[float]]:
    """{pagina: [rendimento di ogni post letto]} da tutti i post già letti (archivio della pagina corrente)."""
    with _lock:
        rows = _db().execute("SELECT owner, engagement FROM post_stats").fetchall()
    out: dict = {}
    for r in rows:
        out.setdefault((r["owner"] or "").lower(), []).append(float(r["engagement"] or 0))
    return out


def save_ranking(items: list[dict]) -> None:
    with _lock:
        _db().execute("INSERT INTO rankings (created_at, data) VALUES (?,?)",
                      (_now(), json.dumps(items, ensure_ascii=False)))
        _db().commit()


def last_ranking() -> list[dict]:
    with _lock:
        row = _db().execute("SELECT data FROM rankings ORDER BY id DESC LIMIT 1").fetchone()
    return json.loads(row["data"]) if row else []


def all_jobs_light(limit: int = 500) -> list[dict]:
    """Post preparati dal bot (descrizione, hook, CTA, natura) per confrontarli con quelli pubblicati."""
    with _lock:
        rows = _db().execute("SELECT id, post_json, created_at FROM jobs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        p = json.loads(r["post_json"])
        cta = p.get("cta") or {}
        out.append({"id": r["id"], "descrizione": p.get("descrizione", ""), "tipo_hook": p.get("tipo_hook"),
                    "natura": p.get("natura"), "formato": p.get("formato"),
                    "cta_tipo": cta.get("tipo"), "manuale": cta.get("manuale") or "", "creato": r["created_at"],
                    "palette": (p.get("_look") or {}).get("palette"),
                    "stile_grafico": (p.get("_look") or {}).get("stile"),
                    "formato_narrativo": (p.get("_idea") or {}).get("formato")})
    return out


# ---------------------------------------------------------------- diagnostica

def save_diag(tipo: str, job_id: int | None, dati: dict) -> None:
    with _lock:
        _db().execute("INSERT INTO diag (tipo, job_id, dati, creato) VALUES (?,?,?,?)",
                      (tipo, job_id, json.dumps(dati, ensure_ascii=False), _now()))
        _db().commit()


def list_diag(since_iso: str) -> list[dict]:
    with _lock:
        rows = _db().execute("SELECT tipo, job_id, dati, creato FROM diag WHERE creato >= ? ORDER BY id", (since_iso,)).fetchall()
    return [{"tipo": r["tipo"], "job_id": r["job_id"], "dati": json.loads(r["dati"]), "creato": r["creato"]} for r in rows]


# ---------------------------------------------------------------- lavori in corso (per avvisare dopo un riavvio)

def start_work(chat_id: int, descrizione: str) -> int:
    with _lock:
        cur = _db().execute("INSERT INTO in_corso (chat_id, descrizione, creato) VALUES (?,?,?)",
                            (chat_id, descrizione, _now()))
        _db().commit()
        return cur.lastrowid


def end_work(work_id: int) -> None:
    with _lock:
        _db().execute("DELETE FROM in_corso WHERE id=?", (work_id,))
        _db().commit()


def pop_unfinished() -> list[dict]:
    with _lock:
        rows = _db().execute("SELECT chat_id, descrizione FROM in_corso").fetchall()
        _db().execute("DELETE FROM in_corso")
        _db().commit()
    return [{"chat_id": r["chat_id"], "descrizione": r["descrizione"]} for r in rows]
