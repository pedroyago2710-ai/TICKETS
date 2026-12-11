import os
import discord
from discord.ext import commands
from discord import app_commands
import sqlite3
import io
import datetime
import database

# Puxa o token direto da variável de ambiente da Hyze Cloud
TOKEN = os.getenv("TOKEN")

class BotTickets(commands.Bot):
    def __init__(self):
        intents = discord.Intents.all()
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        database.init_db()
        self.add_view(PainelTicketView())
        self.add_view(ControlesTicketView())
        await self.tree.sync()
        print("Sistema online e comandos sincronizados!")

bot = BotTickets()

# --- MODAL PARA REGISTRAR LUCRO ---
class ModalVenda(discord.ui.Modal, title="Registrar Faturamento do Ticket"):
    valor_bruto = discord.ui.TextInput(label="Valor Total Recebido (Ex: 50.00)", placeholder="50.00", required=True)
    lucro_liquido = discord.ui.TextInput(label="Lucro Líquido da Casa/Seu (Ex: 15.00)", placeholder="15.00", required=True)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            bruto = float(self.valor_bruto.value.replace(",", "."))
            lucro = float(self.lucro_liquido.value.replace(",", "."))
        except ValueError:
            return await interaction.response.send_message("❌ Digite apenas números válidos (ex: 25.50).", ephemeral=True)

        conn = sqlite3.connect("sistema_tickets.db")
        cursor = conn.cursor()
        cursor.execute("SELECT staff_id FROM tickets WHERE channel_id = ?", (interaction.channel.id,))
        res = cursor.fetchone()
        conn.close()

        staff_id = res[0] if (res and res[0]) else interaction.user.id
        database.registrar_venda(staff_id, interaction.channel.id, bruto, lucro)

        embed = discord.Embed(title="💰 Venda Registrada no Ticket!", color=discord.Color.green())
        embed.add_field(name="Atendente", value=f"<@{staff_id}>", inline=True)
        embed.add_field(name="Receita Bruta", value=f"R$ {bruto:.2f}", inline=True)
        embed.add_field(name="Lucro Líquido", value=f"R$ {lucro:.2f}", inline=True)
        await interaction.response.send_message(embed=embed)

# --- BOTÕES DENTRO DO TICKET ---
class ControlesTicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Assumir Ticket", style=discord.ButtonStyle.primary, custom_id="assumir_ticket", emoji="🙋‍♂️")
    async def assumir(self, interaction: discord.Interaction, button: discord.ui.Button):
        conn = sqlite3.connect("sistema_tickets.db")
        cursor = conn.cursor()
        cursor.execute("SELECT staff_role_id FROM config WHERE guild_id = ?", (interaction.guild.id,))
        cfg = cursor.fetchone()
        
        if cfg and cfg[0]:
            role = interaction.guild.get_role(cfg[0])
            if role not in interaction.user.roles and not interaction.user.guild_permissions.administrator:
                conn.close()
                return await interaction.response.send_message("❌ Apenas a Staff pode assumir tickets!", ephemeral=True)

        cursor.execute("UPDATE tickets SET staff_id = ? WHERE channel_id = ?", (interaction.user.id, interaction.channel.id))
        conn.commit()
        conn.close()

        await interaction.channel.edit(topic=f"Atendido por: {interaction.user.name} ({interaction.user.id})")
        await interaction.response.send_message(f"✅ {interaction.user.mention} assumiu este atendimento! A receita deste ticket será vinculada a você.")

    @discord.ui.button(label="Registrar Receita/Lucro", style=discord.ButtonStyle.success, custom_id="registrar_lucro", emoji="💸")
    async def lucro(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ModalVenda())

    @discord.ui.button(label="Fechar & Gerar Log", style=discord.ButtonStyle.danger, custom_id="fechar_ticket", emoji="🔒")
    async def fechar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("⏳ Gerando transcript e fechando o ticket em 5 segundos...")

        # Gerar Transcript das mensagens
        mensagens = []
        async for msg in interaction.channel.history(limit=500, oldest_first=True):
            hora = msg.created_at.strftime("%d/%m/%Y %H:%M")
            mensagens.append(f"[{hora}] {msg.author.name}: {msg.content}")
        
        transcript_texto = "\n".join(mensagens)
        arquivo = discord.File(io.BytesIO(transcript_texto.encode("utf-8")), filename=f"transcript-{interaction.channel.name}.txt")

        # Buscar dados do ticket e financeiro
        conn = sqlite3.connect("sistema_tickets.db")
        cursor = conn.cursor()
        cursor.execute("SELECT user_id, staff_id, categoria FROM tickets WHERE channel_id = ?", (interaction.channel.id,))
        t_data = cursor.fetchone()
        
        cursor.execute("SELECT SUM(valor_bruto), SUM(lucro_liquido) FROM financeiro WHERE ticket_channel = ?", (interaction.channel.id,))
        fin_data = cursor.fetchone()

        cursor.execute("SELECT log_channel_id FROM config WHERE guild_id = ?", (interaction.guild.id,))
        cfg = cursor.fetchone()
        conn.close()

        if cfg and cfg[0]:
            log_channel = interaction.guild.get_channel(cfg[0])
            if log_channel:
                embed_log = discord.Embed(title="📑 Ticket Finalizado", color=discord.Color.orange(), timestamp=datetime.datetime.now())
                embed_log.add_field(name="Ticket", value=interaction.channel.name, inline=True)
                embed_log.add_field(name="Cliente", value=f"<@{t_data[0]}>" if t_data else "Desconhecido", inline=True)
                embed_log.add_field(name="Atendente", value=f"<@{t_data[1]}>" if (t_data and t_data[1]) else "Ninguém assumiu", inline=True)
                embed_log.add_field(name="Receita Gerada", value=f"R$ {(fin_data[0] or 0.0):.2f}", inline=True)
                embed_log.add_field(name="Lucro Líquido", value=f"R$ {(fin_data[1] or 0.0):.2f}", inline=True)
                await log_channel.send(embed=embed_log, file=arquivo)

        await discord.utils.sleep_until(discord.utils.utcnow() + datetime.timedelta(seconds=5))
        await interaction.channel.delete()

# --- MENU DE ABERTURA DE TICKET ---
class SelectCategoria(discord.ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(label="Compras / Apostas", description="Abrir atendimento financeiro", emoji="💰"),
            discord.SelectOption(label="Suporte Geral", description="Tirar dúvidas ou resolver problemas", emoji="🛠️"),
            discord.SelectOption(label="Denúncias", description="Reportar algum membro", emoji="🚨"),
        ]
        super().__init__(placeholder="Selecione o motivo do atendimento...", min_values=1, max_values=1, options=options, custom_id="select_ticket")

    async def callback(self, interaction: discord.Interaction):
        categoria_nome = self.values[0]
        conn = sqlite3.connect("sistema_tickets.db")
        cursor = conn.cursor()
        cursor.execute("SELECT staff_role_id, category_id FROM config WHERE guild_id = ?", (interaction.guild.id,))
        cfg = cursor.fetchone()

        category = interaction.guild.get_channel(cfg[1]) if (cfg and cfg[1]) else None
        staff_role = interaction.guild.get_role(cfg[0]) if (cfg and cfg[0]) else None

        overwrites = {
            interaction.guild.default_role: discord.PermissionOverwrite(read_messages=False),
            interaction.user: discord.PermissionOverwrite(read_messages=True, send_messages=True, attach_files=True),
            interaction.guild.me: discord.PermissionOverwrite(read_messages=True, send_messages=True)
        }
        if staff_role:
            overwrites[staff_role] = discord.PermissionOverwrite(read_messages=True, send_messages=True)

        canal = await interaction.guild.create_text_channel(
            name=f"ticket-{interaction.user.name}",
            category=category,
            overwrites=overwrites
        )

        cursor.execute(
            "INSERT INTO tickets (channel_id, user_id, staff_id, categoria, status) VALUES (?, ?, ?, ?, ?)",
            (canal.id, interaction.user.id, None, categoria_nome, "aberto")
        )
        conn.commit()
        conn.close()

        embed = discord.Embed(
            title=f"🎫 Atendimento: {categoria_nome}",
            description=f"Olá {interaction.user.mention}, aguarde um atendente assumir seu ticket.\n\n**Staff:** Use os botões abaixo para gerenciar o atendimento e registrar os valores.",
            color=discord.Color.blue()
        )
        await canal.send(content=f"{interaction.user.mention} {staff_role.mention if staff_role else ''}", embed=embed, view=ControlesTicketView())
        await interaction.response.send_message(f"✅ Seu ticket foi criado: {canal.mention}", ephemeral=True)

class PainelTicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(SelectCategoria())

# --- COMANDOS SLASH ---
@bot.tree.command(name="config", description="Configura os cargos e canais do sistema de tickets")
@app_commands.checks.has_permissions(administrator=True)
async def config(interaction: discord.Interaction, cargo_staff: discord.Role, canal_logs: discord.TextChannel, categoria_tickets: discord.CategoryChannel):
    conn = sqlite3.connect("sistema_tickets.db")
    cursor = conn.cursor()
    cursor.execute("""
        INSERT OR REPLACE INTO config (guild_id, staff_role_id, log_channel_id, category_id)
        VALUES (?, ?, ?, ?)
    """, (interaction.guild.id, cargo_staff.id, canal_logs.id, categoria_tickets.id))
    conn.commit()
    conn.close()
    await interaction.response.send_message(f"✅ Configurado!\n**Staff:** {cargo_staff.mention}\n**Logs:** {canal_logs.mention}\n**Categoria:** {categoria_tickets.name}", ephemeral=True)

@bot.tree.command(name="painel", description="Envia o painel de abertura de tickets")
@app_commands.checks.has_permissions(administrator=True)
async def painel(interaction: discord.Interaction):
    embed = discord.Embed(
        title="📩 Central de Atendimento",
        description="Selecione abaixo a categoria desejada para abrir um ticket privado com nossa equipe.",
        color=discord.Color.dark_theme()
    )
    await interaction.channel.send(embed=embed, view=PainelTicketView())
    await interaction.response.send_message("Painel enviado!", ephemeral=True)

@bot.tree.command(name="receita", description="Vê os ganhos e atendimentos de um atendente")
async def receita(interaction: discord.Interaction, membro: discord.Member = None):
    alvo = membro or interaction.user
    qtd, bruto, lucro = database.get_stats_staff(alvo.id)
    
    embed = discord.Embed(title=f"📊 Desempenho Financeiro - {alvo.display_name}", color=discord.Color.gold())
    embed.add_field(name="Tickets Finalizados", value=f"`{qtd}`", inline=True)
    embed.add_field(name="Receita Total Movimentada", value=f"`R$ {bruto:.2f}`", inline=True)
    embed.add_field(name="Lucro Líquido Gerado", value=f"`R$ {lucro:.2f}`", inline=True)
    await interaction.response.send_message(embed=embed)

if not TOKEN:
    raise ValueError("Erro: A variável de ambiente TOKEN não foi configurada na Hyze Cloud!")

bot.run(TOKEN)
