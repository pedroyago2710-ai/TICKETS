import sqlite3

DB_NAME = "sistema_tickets.db"

def _garantir_colunas(cursor, tabela: str, colunas_esperadas: dict):
    cursor.execute(f"PRAGMA table_info({tabela})")
    colunas_atuais = {row[1] for row in cursor.fetchall()}
    for col_nome, col_tipo in colunas_esperadas.items():
        if col_nome not in colunas_atuais:
            cursor.execute(f"ALTER TABLE {tabela} ADD COLUMN {col_nome} {col_tipo}")

def init_db():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS config (
            guild_id INTEGER PRIMARY KEY,
            staff_role_id INTEGER,
            admin_role_id INTEGER,
            log_channel_id INTEGER,
            finance_log_id INTEGER,
            default_category_id INTEGER,
            painel_titulo TEXT DEFAULT '🎫 Central de Suporte',
            painel_desc TEXT DEFAULT 'Precisa de ajuda? Selecione uma opção abaixo para abrir um ticket.',
            painel_cor TEXT DEFAULT '#1E6BFF',
            painel_banner TEXT DEFAULT '',
            painel_thumb TEXT DEFAULT '',
            comissao_staff REAL DEFAULT 0.0,
            taxa_fixa_org REAL DEFAULT 0.0
        )
    """)

    _garantir_colunas(cursor, "config", {
        "staff_role_id": "INTEGER",
        "admin_role_id": "INTEGER",
        "log_channel_id": "INTEGER",
        "finance_log_id": "INTEGER",
        "default_category_id": "INTEGER",
        "painel_titulo": "TEXT DEFAULT '🎫 Central de Suporte'",
        "painel_desc": "TEXT DEFAULT 'Precisa de ajuda? Selecione uma opção abaixo para abrir um ticket.'",
        "painel_cor": "TEXT DEFAULT '#1E6BFF'",
        "painel_banner": "TEXT DEFAULT ''",
        "painel_thumb": "TEXT DEFAULT ''",
        "comissao_staff": "REAL DEFAULT 0.0",
        "taxa_fixa_org": "REAL DEFAULT 0.0",
    })

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS categorias (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER,
            nome TEXT,
            descricao TEXT,
            emoji TEXT,
            discord_cat_id INTEGER,
            cargo_especifico_id INTEGER,
            topico_channel_id INTEGER
        )
    """)

    _garantir_colunas(cursor, "categorias", {
        "guild_id": "INTEGER",
        "nome": "TEXT",
        "descricao": "TEXT",
        "emoji": "TEXT",
        "discord_cat_id": "INTEGER",
        "cargo_especifico_id": "INTEGER",
        "topico_channel_id": "INTEGER",
    })

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS tickets (
            channel_id INTEGER PRIMARY KEY,
            guild_id INTEGER,
            user_id INTEGER,
            staff_id INTEGER,
            categoria TEXT,
            status TEXT
        )
    """)

    _garantir_colunas(cursor, "tickets", {
        "guild_id": "INTEGER",
        "user_id": "INTEGER",
        "staff_id": "INTEGER",
        "categoria": "TEXT",
        "status": "TEXT",
    })

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS financeiro (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER,
            staff_id INTEGER,
            ticket_channel INTEGER,
            valor_bruto REAL DEFAULT 0.0,
            lucro_casa REAL DEFAULT 0.0,
            comissao_atendente REAL DEFAULT 0.0,
            data TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    _garantir_colunas(cursor, "financeiro", {
        "guild_id": "INTEGER",
        "staff_id": "INTEGER",
        "ticket_channel": "INTEGER",
        "valor_bruto": "REAL DEFAULT 0.0",
        "lucro_casa": "REAL DEFAULT 0.0",
        "comissao_atendente": "REAL DEFAULT 0.0",
        "data": "TIMESTAMP DEFAULT CURRENT_TIMESTAMP",
    })

    cursor.execute("PRAGMA table_info(financeiro)")
    colunas_fin = {row[1] for row in cursor.fetchall()}
    if "lucro_liquido" in colunas_fin:
        cursor.execute("""
            UPDATE financeiro
            SET lucro_casa = COALESCE(lucro_casa, lucro_liquido, 0.0)
            WHERE lucro_casa IS NULL OR lucro_casa = 0.0
        """)

    conn.commit()
    conn.close()

def ensure_guild(guild_id):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("INSERT OR IGNORE INTO config (guild_id) VALUES (?)", (guild_id,))
    conn.commit()
    conn.close()

def get_config(guild_id):
    ensure_guild(guild_id)
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM config WHERE guild_id = ?", (guild_id,))
    row = cursor.fetchone()
    conn.close()
    return dict(row)

def update_config(guild_id, **kwargs):
    ensure_guild(guild_id)
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    for key, value in kwargs.items():
        cursor.execute(f"UPDATE config SET {key} = ? WHERE guild_id = ?", (value, guild_id))
    conn.commit()
    conn.close()

def add_categoria(guild_id, nome, descricao, emoji, discord_cat_id=None, cargo_id=None, topico_channel_id=None):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO categorias (guild_id, nome, descricao, emoji, discord_cat_id, cargo_especifico_id, topico_channel_id)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (guild_id, nome, descricao, emoji, discord_cat_id, cargo_id, topico_channel_id))
    new_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return new_id

def update_categoria_topico(guild_id, cat_id, topico_channel_id):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE categorias SET topico_channel_id = ? WHERE guild_id = ? AND id = ?",
        (topico_channel_id, guild_id, cat_id)
    )
    conn.commit()
    conn.close()

def get_categorias(guild_id):
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM categorias WHERE guild_id = ?", (guild_id,))
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return rows

def remove_categoria(guild_id, cat_id):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM categorias WHERE guild_id = ? AND id = ?", (guild_id, cat_id))
    deleted = cursor.rowcount
    conn.commit()
    conn.close()
    return deleted > 0

def registrar_taxa_ticket_finalizado(guild_id, staff_id, channel_id, taxa_fixa_org):
    """Registra a taxa fixa da org para um ticket que foi assumido e finalizado."""
    if not staff_id or not taxa_fixa_org or taxa_fixa_org <= 0:
        return 0.0
    valor = round(float(taxa_fixa_org), 2)
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO financeiro (guild_id, staff_id, ticket_channel, valor_bruto, lucro_casa, comissao_atendente)
        VALUES (?, ?, ?, 0.0, ?, 0.0)
    """, (guild_id, staff_id, channel_id, valor))
    conn.commit()
    conn.close()
    return valor

def registrar_venda(guild_id, staff_id, channel_id, bruto, lucro_casa, comissao):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO financeiro (guild_id, staff_id, ticket_channel, valor_bruto, lucro_casa, comissao_atendente)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (guild_id, staff_id, channel_id, bruto, lucro_casa, comissao))
    conn.commit()
    conn.close()

def get_stats_staff(guild_id, staff_id):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("""
        SELECT COUNT(*), SUM(valor_bruto), SUM(lucro_casa), SUM(comissao_atendente)
        FROM financeiro WHERE guild_id = ? AND staff_id = ?
    """, (guild_id, staff_id))
    res = cursor.fetchone()
    conn.close()
    return (res[0] or 0, res[1] or 0.0, res[2] or 0.0, res[3] or 0.0)

def get_ranking(guild_id):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("""
        SELECT staff_id, COUNT(*) as qtd, SUM(valor_bruto) as bruto, SUM(lucro_casa) as lucro_org, SUM(comissao_atendente) as comissao
        FROM financeiro WHERE guild_id = ?
        GROUP BY staff_id
        ORDER BY lucro_org DESC, qtd DESC LIMIT 10
    """, (guild_id,))
    rows = cursor.fetchall()
    conn.close()
    return rows
