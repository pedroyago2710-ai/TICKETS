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

    # Configurações gerais e visuais do servidor
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS config (
            guild_id INTEGER PRIMARY KEY,
            staff_role_id INTEGER,
            admin_role_id INTEGER,
            log_channel_id INTEGER,
            finance_log_id INTEGER,
            default_category_id INTEGER,
            painel_titulo TEXT DEFAULT '📩 Central de Atendimento',
            painel_desc TEXT DEFAULT 'Selecione abaixo a categoria desejada para abrir um ticket privado.',
            painel_cor TEXT DEFAULT '#2b2d31',
            painel_banner TEXT DEFAULT '',
            painel_thumb TEXT DEFAULT '',
            comissao_staff REAL DEFAULT 0.0
        )
    """)

    _garantir_colunas(cursor, "config", {
        "staff_role_id": "INTEGER",
        "admin_role_id": "INTEGER",
        "log_channel_id": "INTEGER",
        "finance_log_id": "INTEGER",
        "default_category_id": "INTEGER",
        "painel_titulo": "TEXT DEFAULT '📩 Central de Atendimento'",
        "painel_desc": "TEXT DEFAULT 'Selecione abaixo a categoria desejada para abrir um ticket privado.'",
        "painel_cor": "TEXT DEFAULT '#2b2d31'",
        "painel_banner": "TEXT DEFAULT ''",
        "painel_thumb": "TEXT DEFAULT ''",
        "comissao_staff": "REAL DEFAULT 0.0",
    })

    # Categorias personalizadas do menu dropdown
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS categorias (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER,
            nome TEXT,
            descricao TEXT,
            emoji TEXT,
            discord_cat_id INTEGER,
            cargo_especifico_id INTEGER
        )
    """)

    # Tickets ativos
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

    # Registro financeiro
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS financeiro (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER,
            staff_id INTEGER,
            ticket_channel INTEGER,
            valor_bruto REAL,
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

    # Se existia a coluna antiga 'lucro_liquido', copia os valores para 'lucro_casa'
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

def add_categoria(guild_id, nome, descricao, emoji, discord_cat_id=None, cargo_id=None):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO categorias (guild_id, nome, descricao, emoji, discord_cat_id, cargo_especifico_id)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (guild_id, nome, descricao, emoji, discord_cat_id, cargo_id))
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
        SELECT staff_id, COUNT(*) as qtd, SUM(valor_bruto) as bruto, SUM(lucro_casa) as lucro, SUM(comissao_atendente) as comissao
        FROM financeiro WHERE guild_id = ?
        GROUP BY staff_id
        ORDER BY bruto DESC LIMIT 10
    """, (guild_id,))
    rows = cursor.fetchall()
    conn.close()
    return rows
