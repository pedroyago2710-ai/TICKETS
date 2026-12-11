import os
import sqlite3
from typing import Any

DB_NAME = os.getenv("DB_NAME", "tickets.db")


def conectar() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with conectar() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS config (
                guild_id INTEGER PRIMARY KEY,
                painel_titulo TEXT NOT NULL DEFAULT '🎫 Central de Suporte',
                painel_desc TEXT NOT NULL DEFAULT 'Precisa de ajuda? Selecione uma opção abaixo para abrir um ticket.',
                painel_cor TEXT NOT NULL DEFAULT '#1E6BFF',
                painel_thumb TEXT DEFAULT '',
                painel_banner TEXT DEFAULT '',
                staff_role_id INTEGER,
                admin_role_id INTEGER,
                log_channel_id INTEGER,
                finance_log_id INTEGER,
                default_category_id INTEGER,
                taxa_fixa_org REAL NOT NULL DEFAULT 0.0
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS categorias (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                nome TEXT NOT NULL,
                descricao TEXT DEFAULT 'Abrir atendimento',
                emoji TEXT DEFAULT '🎫',
                discord_cat_id INTEGER,
                cargo_especifico_id INTEGER,
                topico_channel_id INTEGER
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                channel_id INTEGER NOT NULL UNIQUE,
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                staff_id INTEGER,
                categoria TEXT NOT NULL DEFAULT 'suporte',
                status TEXT NOT NULL DEFAULT 'aberto',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS lancamentos_org (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                staff_id INTEGER NOT NULL,
                channel_id INTEGER,
                bruto REAL NOT NULL DEFAULT 0.0,
                lucro_org REAL NOT NULL DEFAULT 0.0,
                comissao REAL NOT NULL DEFAULT 0.0,
                qtd_tickets INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()


def ensure_guild(guild_id: int) -> dict[str, Any]:
    with conectar() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO config (guild_id) VALUES (?)",
            (guild_id,),
        )
        conn.commit()
    return get_config(guild_id)


def get_config(guild_id: int) -> dict[str, Any]:
    with conectar() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO config (guild_id) VALUES (?)",
            (guild_id,),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM config WHERE guild_id = ?",
            (guild_id,),
        ).fetchone()
        return dict(row) if row else {"guild_id": guild_id}


def update_config(guild_id: int, **kwargs: Any) -> None:
    if not kwargs:
        return
    get_config(guild_id)
    colunas_permitidas = {
        "painel_titulo",
        "painel_desc",
        "painel_cor",
        "painel_thumb",
        "painel_banner",
        "staff_role_id",
        "admin_role_id",
        "log_channel_id",
        "finance_log_id",
        "default_category_id",
        "taxa_fixa_org",
    }
    filtrados = {k: v for k, v in kwargs.items() if k in colunas_permitidas}
    if not filtrados:
        return
    set_clause = ", ".join(f"{col} = ?" for col in filtrados)
    valores = list(filtrados.values()) + [guild_id]
    with conectar() as conn:
        conn.execute(f"UPDATE config SET {set_clause} WHERE guild_id = ?", valores)
        conn.commit()


def get_categorias(guild_id: int) -> list[dict[str, Any]]:
    with conectar() as conn:
        rows = conn.execute(
            "SELECT * FROM categorias WHERE guild_id = ? ORDER BY id ASC",
            (guild_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def add_categoria(
    guild_id: int,
    nome: str,
    descricao: str = "Abrir atendimento",
    emoji: str = "🎫",
    discord_cat_id: int | None = None,
    cargo_especifico_id: int | None = None,
    topico_channel_id: int | None = None,
) -> int:
    with conectar() as conn:
        cur = conn.execute(
            """
            INSERT INTO categorias (
                guild_id, nome, descricao, emoji, discord_cat_id, cargo_especifico_id, topico_channel_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (guild_id, nome, descricao, emoji, discord_cat_id, cargo_especifico_id, topico_channel_id),
        )
        conn.commit()
        return int(cur.lastrowid)


def remove_categoria(guild_id: int, categoria_id: int) -> None:
    with conectar() as conn:
        conn.execute(
            "DELETE FROM categorias WHERE guild_id = ? AND id = ?",
            (guild_id, categoria_id),
        )
        conn.commit()


def update_categoria_topico(guild_id: int, categoria_id: int, topico_channel_id: int | None) -> None:
    with conectar() as conn:
        conn.execute(
            "UPDATE categorias SET topico_channel_id = ? WHERE guild_id = ? AND id = ?",
            (topico_channel_id, guild_id, categoria_id),
        )
        conn.commit()


def registrar_venda(
    guild_id: int,
    staff_id: int,
    channel_id: int | None,
    bruto: float,
    lucro_org: float,
    comissao: float,
    qtd_tickets: int = 1,
) -> None:
    with conectar() as conn:
        conn.execute(
            """
            INSERT INTO lancamentos_org (
                guild_id, staff_id, channel_id, bruto, lucro_org, comissao, qtd_tickets
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (guild_id, staff_id, channel_id, bruto, lucro_org, comissao, qtd_tickets),
        )
        conn.commit()


def registrar_taxa_ticket_finalizado(
    guild_id: int,
    staff_id: int,
    channel_id: int,
    taxa_org: float,
) -> float:
    valor = round(float(taxa_org), 2)
    registrar_venda(
        guild_id=guild_id,
        staff_id=staff_id,
        channel_id=channel_id,
        bruto=valor,
        lucro_org=valor,
        comissao=0.0,
        qtd_tickets=1,
    )
    return valor


def get_ranking(guild_id: int) -> list[tuple[int, int, float, float, float]]:
    with conectar() as conn:
        rows = conn.execute(
            """
            SELECT
                staff_id,
                COALESCE(SUM(qtd_tickets), COUNT(*)) AS qtd,
                COALESCE(SUM(bruto), 0.0) AS bruto,
                COALESCE(SUM(lucro_org), 0.0) AS lucro_org,
                COALESCE(SUM(comissao), 0.0) AS comissao
            FROM lancamentos_org
            WHERE guild_id = ?
            GROUP BY staff_id
            ORDER BY lucro_org DESC, qtd DESC
            """,
            (guild_id,),
        ).fetchall()
        return [
            (
                int(r["staff_id"]),
                int(r["qtd"] or 0),
                float(r["bruto"] or 0.0),
                float(r["lucro_org"] or 0.0),
                float(r["comissao"] or 0.0),
            )
            for r in rows
        ]
