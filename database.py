import sqlite3
from typing import Any


class Database:
    def __init__(self, db_path: str = "tickets_eagle.db"):
        self.db_path = db_path
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS guild_config (
                    guild_id INTEGER PRIMARY KEY,
                    panel_title TEXT NOT NULL DEFAULT 'EAGLE ATENDIMENTO',
                    panel_description TEXT NOT NULL DEFAULT 'Precisa de ajuda? Abra um ticket e nossa equipe estará pronta para atender você!',
                    accent_color TEXT NOT NULL DEFAULT '#1E6BFF',
                    banner_url TEXT,
                    mode TEXT NOT NULL DEFAULT 'channel',
                    base_id INTEGER,
                    staff_role_id INTEGER,
                    log_channel_id INTEGER,
                    fixed_fee REAL NOT NULL DEFAULT 0.0,
                    transcript_enabled INTEGER NOT NULL DEFAULT 1,
                    dm_on_close INTEGER NOT NULL DEFAULT 1
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS categories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT 'Atendimento da organização',
                    emoji TEXT NOT NULL DEFAULT '🎫',
                    target_id INTEGER,
                    enabled INTEGER NOT NULL DEFAULT 1
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tickets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    channel_id INTEGER NOT NULL UNIQUE,
                    opener_id INTEGER NOT NULL,
                    staff_id INTEGER,
                    category_name TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'open',
                    rating REAL,
                    fee_amount REAL NOT NULL DEFAULT 0.0,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    closed_at TEXT
                )
                """
            )
            conn.commit()

    def ensure_guild(self, guild_id: int) -> dict[str, Any]:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO guild_config (guild_id) VALUES (?)",
                (guild_id,),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM guild_config WHERE guild_id = ?",
                (guild_id,),
            ).fetchone()
            return dict(row) if row else {}

    def update_guild_config(self, guild_id: int, **kwargs: Any) -> None:
        if not kwargs:
            return
        self.ensure_guild(guild_id)
        allowed_cols = {
            "panel_title",
            "panel_description",
            "accent_color",
            "banner_url",
            "mode",
            "base_id",
            "staff_role_id",
            "log_channel_id",
            "fixed_fee",
            "transcript_enabled",
            "dm_on_close",
        }
        filtered = {k: v for k, v in kwargs.items() if k in allowed_cols}
        if not filtered:
            return

        assignments = ", ".join(f"{col} = ?" for col in filtered)
        values = list(filtered.values()) + [guild_id]
        with self._connect() as conn:
            conn.execute(
                f"UPDATE guild_config SET {assignments} WHERE guild_id = ?",
                values,
            )
            conn.commit()

    def add_category(
        self,
        guild_id: int,
        name: str,
        description: str,
        emoji: str = "🎫",
        target_id: int | None = None,
    ) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO categories (guild_id, name, description, emoji, target_id, enabled)
                VALUES (?, ?, ?, ?, ?, 1)
                """,
                (guild_id, name.strip(), description.strip(), emoji.strip() or "🎫", target_id),
            )
            conn.commit()
            return int(cur.lastrowid)

    def get_categories(self, guild_id: int, only_enabled: bool = True) -> list[dict[str, Any]]:
        query = "SELECT * FROM categories WHERE guild_id = ?"
        params: list[Any] = [guild_id]
        if only_enabled:
            query += " AND enabled = 1"
        query += " ORDER BY id ASC"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
            return [dict(r) for r in rows]

    def remove_category(self, guild_id: int, category_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM categories WHERE guild_id = ? AND id = ?",
                (guild_id, category_id),
            )
            conn.commit()
            return cur.rowcount > 0

    def create_ticket(
        self,
        guild_id: int,
        channel_id: int,
        opener_id: int,
        category_name: str,
    ) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO tickets (guild_id, channel_id, opener_id, category_name, status)
                VALUES (?, ?, ?, ?, 'open')
                """,
                (guild_id, channel_id, opener_id, category_name),
            )
            conn.commit()
            return int(cur.lastrowid)

    def claim_ticket(self, channel_id: int, staff_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE tickets
                SET staff_id = COALESCE(staff_id, ?)
                WHERE channel_id = ?
                """,
                (staff_id, channel_id),
            )
            conn.commit()

    def close_ticket(self, channel_id: int, fee_amount: float) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM tickets WHERE channel_id = ?",
                (channel_id,),
            ).fetchone()
            if not row:
                return None

            ticket = dict(row)
            applied_fee = float(fee_amount) if ticket.get("staff_id") else 0.0
            conn.execute(
                """
                UPDATE tickets
                SET status = 'closed',
                    fee_amount = ?,
                    closed_at = CURRENT_TIMESTAMP
                WHERE channel_id = ?
                """,
                (applied_fee, channel_id),
            )
            conn.commit()
            ticket["status"] = "closed"
            ticket["fee_amount"] = applied_fee
            return ticket

    def get_stats(self, guild_id: int) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN status = 'open' THEN 1 ELSE 0 END) AS abertos,
                    SUM(CASE WHEN status = 'closed' THEN 1 ELSE 0 END) AS fechados,
                    SUM(CASE WHEN status = 'archived' THEN 1 ELSE 0 END) AS arquivados,
                    AVG(rating) AS avg_rating,
                    COALESCE(SUM(CASE WHEN status = 'closed' THEN fee_amount ELSE 0.0 END), 0.0) AS lucro_org
                FROM tickets
                WHERE guild_id = ?
                """,
                (guild_id,),
            ).fetchone()

            if not row:
                return {
                    "total": 0,
                    "abertos": 0,
                    "fechados": 0,
                    "arquivados": 0,
                    "avaliacao_media": "Sem avaliações",
                    "lucro_org": 0.0,
                }

            avg_val = row["avg_rating"]
            avg_str = f"{avg_val:.1f}/5.0" if avg_val is not None else "Sem avaliações"
            return {
                "total": int(row["total"] or 0),
                "abertos": int(row["abertos"] or 0),
                "fechados": int(row["fechados"] or 0),
                "arquivados": int(row["arquivados"] or 0),
                "avaliacao_media": avg_str,
                "lucro_org": float(row["lucro_org"] or 0.0),
            }
            
