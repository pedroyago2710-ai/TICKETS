import sqlite3

def init_db():
    conn = sqlite3.connect("sistema_tickets.db")
    cursor = conn.cursor()
    
    # Tabela de configurações do servidor
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS config (
            guild_id INTEGER PRIMARY KEY,
            staff_role_id INTEGER,
            log_channel_id INTEGER,
            category_id INTEGER
        )
    """)
    
    # Tabela de tickets ativos
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS tickets (
            channel_id INTEGER PRIMARY KEY,
            user_id INTEGER,
            staff_id INTEGER,
            categoria TEXT,
            status TEXT
        )
    """)
    
    # Tabela financeira dos atendentes
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS financeiro (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            staff_id INTEGER,
            ticket_channel INTEGER,
            valor_bruto REAL,
            lucro_liquido REAL,
            data TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    conn.close()

def registrar_venda(staff_id, channel_id, bruto, lucro):
    conn = sqlite3.connect("sistema_tickets.db")
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO financeiro (staff_id, ticket_channel, valor_bruto, lucro_liquido) VALUES (?, ?, ?, ?)",
        (staff_id, channel_id, bruto, lucro)
    )
    conn.commit()
    conn.close()

def get_stats_staff(staff_id):
    conn = sqlite3.connect("sistema_tickets.db")
    cursor = conn.cursor()
    cursor.execute("""
        SELECT COUNT(*), SUM(valor_bruto), SUM(lucro_liquido) 
        FROM financeiro WHERE staff_id = ?
    """, (staff_id,))
    res = cursor.fetchone()
    conn.close()
    return (res[0] or 0, res[1] or 0.0, res[2] or 0.0)
