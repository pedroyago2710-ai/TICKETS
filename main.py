import os
import discord
from discord.ext import commands
from discord import app_commands
import sqlite3
import io
import datetime
import database

TOKEN = os.getenv("TOKEN")

def parse_cor(hex_str: str) -> discord.Color:
    try:
        limpo = hex_str.strip().lstrip("#")
        return discord.Color(int(limpo, 16))
    except Exception:
        return discord.Color.dark_theme()

def tem_perm_staff(member: discord.Member, cfg: dict) -> bool:
    if member.guild_permissions.administrator:
        return True
    role_ids = [r.id for r in member.roles]
    if cfg.get("staff_role_id") and cfg["staff_role_id"] in role_ids:
        return True
    if cfg.get("admin_role_id") and cfg["admin_role_id"] in role_ids:
        return True
    return False

class BotTickets(commands.Bot):
    def __init__(self):
        intents = discord.Intents.all()
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        database.init_db()
        self.add_view(ControlesTicketView())
        # Registra views dinâmicas para todos os servidores já configurados
        conn = sqlite3.connect(database.DB_NAME)
        cursor = conn.cursor()
        cursor.execute("SELECT guild_id FROM config")
        for (gid,) in cursor.fetchall():
            self.add_view(PainelTicketView(gid))
        conn.close()
        await self.tree.sync()
        print("Sistema 100% personalizavel online!")

bot = BotTickets()

# --- MODAL PARA PERSONALIZAR VISUAL DO PAINEL ---
class ModalVisualPainel(discord.ui.Modal, title="Personalizar Embed do Painel"):
    titulo = discord.ui.TextInput(label="Título do Painel", placeholder="Ex: Atendimento Oficial", max_length=100, required=True)
    descricao = discord.ui.TextInput(label="Descrição", style=discord.TextStyle.paragraph, placeholder="Use \\n para pular linha", max_length=1500, required=True)
    cor = discord.ui.TextInput(label="Cor HEX (Ex: #FF0000 ou #00FF88)", placeholder="#2b2d31", max_length=7, required=False)
    banner = discord.ui.TextInput(label="URL do Banner Grande (Opcional)", placeholder="https://...", required=False)
    thumb = discord.ui.TextInput(label="URL da Thumbnail/Logo (Opcional)", placeholder="https://...", required=False)

    async def on_submit(self, interaction: discord.Interaction):
        cor_val = self.cor.value.strip() or "#2b2d31"
        desc_formatada = self.descricao.value.replace("\\n", "\n")
        database.update_config(
            interaction.guild.id,
            painel_titulo=self.titulo.value,
            painel_desc=desc_formatada,
            painel_cor=cor_val,
            painel_banner=self.banner.value.strip(),
            painel_thumb=self.thumb.value.strip()
        )
        await interaction.response.send_message("✅ Visual do painel atualizado! Use `/painel` para enviá-lo.", ephemeral=True)

# --- MODAL PARA REGISTRAR VENDA / LUCRO ---
class ModalVenda(discord.ui.Modal, title="Registrar Faturamento do Ticket"):
    valor_bruto = discord.ui.TextInput(label="Valor Total Recebido (Ex: 50.00)", placeholder="50.00", required=True)
    lucro_liquido = discord.ui.TextInput(label="Lucro da Casa (Ex: 10.00)", placeholder="10.00", required=True)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            bruto = float(self.valor_bruto.value.replace(",", "."))
            lucro_casa = float(self.lucro_liquido.value.replace(",", "."))
        except ValueError:
            return await interaction.response.send_message("❌ Digite apenas números válidos (ex: 25.50).", ephemeral=True)

        cfg = database.get_config(interaction.guild.id)
        pct_comissao = cfg.get("comissao_staff", 0.0)
        comissao = round(lucro_casa * (pct_comissao / 100.0), 2) if pct_comissao > 0 else 0.0

        conn = sqlite3.connect(database.DB_NAME)
        cursor = conn.cursor()
        cursor.execute("SELECT staff_id FROM tickets WHERE channel_id = ?", (interaction.channel.id,))
        res = cursor.fetchone()
        conn.close()

        staff_id = res[0] if (res and res[0]) else interaction.user.id
        database.registrar_venda(interaction.guild.id, staff_id, interaction.channel.id, bruto, lucro_casa, comissao)

        embed = discord.Embed(title="💰 Venda Registrada!", color=discord.Color.green())
        embed.add_field(name="Atendente", value=f"<@{staff_id}>", inline=True)
        embed.add_field(name="Valor Bruto", value=f"R$ {bruto:.2f}", inline=True)
        embed.add_field(name="Lucro da Casa", value=f"R$ {lucro_casa:.2f}", inline=True)
        if comissao > 0:
            embed.add_field(name=f"Comissão Staff ({pct_comissao}%)", value=f"R$ {comissao:.2f}", inline=True)

        await interaction.response.send_message(embed=embed)

        # Manda no canal de logs financeiros se estiver configurado
        if cfg.get("finance_log_id"):
            fin_chan = interaction.guild.get_channel(cfg["finance_log_id"])
            if fin_chan:
                embed.set_footer(text=f"Ticket: {interaction.channel.name}")
                await fin_chan.send(embed=embed)

# --- CONTROLES DENTRO DO TICKET ---
class ControlesTicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Assumir", style=discord.ButtonStyle.primary, custom_id="assumir_ticket", emoji="🙋‍♂️")
    async def assumir(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = database.get_config(interaction.guild.id)
        if not tem_perm_staff(interaction.user, cfg):
            return await interaction.response.send_message("❌ Apenas a Staff pode assumir tickets!", ephemeral=True)

        conn = sqlite3.connect(database.DB_NAME)
        cursor = conn.cursor()
        cursor.execute("UPDATE tickets SET staff_id = ? WHERE channel_id = ?", (interaction.user.id, interaction.channel.id))
        conn.commit()
        conn.close()

        await interaction.channel.edit(topic=f"Atendido por: {interaction.user.name} ({interaction.user.id})")
        await interaction.response.send_message(f"✅ {interaction.user.mention} assumiu este ticket!")

    @discord.ui.button(label="Registrar Lucro", style=discord.ButtonStyle.success, custom_id="registrar_lucro", emoji="💸")
    async def lucro(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = database.get_config(interaction.guild.id)
        if not tem_perm_staff(interaction.user, cfg):
            return await interaction.response.send_message("❌ Apenas a Staff pode registrar valores!", ephemeral=True)
        await interaction.response.send_modal(ModalVenda())

    @discord.ui.button(label="Add Membro", style=discord.ButtonStyle.secondary, custom_id="add_membro_ticket", emoji="➕")
    async def add_membro(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = database.get_config(interaction.guild.id)
        if not tem_perm_staff(interaction.user, cfg):
            return await interaction.response.send_message("❌ Apenas a Staff pode adicionar membros!", ephemeral=True)
        await interaction.response.send_message("Use `/add_usuario @membro` para puxar alguém para este ticket.", ephemeral=True)

    @discord.ui.button(label="Fechar Ticket", style=discord.ButtonStyle.danger, custom_id="fechar_ticket", emoji="🔒")
    async def fechar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("⏳ Gerando transcript e encerrando em 5 segundos...")

        mensagens = []
        async for msg in interaction.channel.history(limit=500, oldest_first=True):
            hora = msg.created_at.strftime("%d/%m/%Y %H:%M")
            mensagens.append(f"[{hora}] {msg.author.name}: {msg.content}")

        transcript_texto = "\n".join(mensagens) or "Sem mensagens."
        arquivo = discord.File(io.BytesIO(transcript_texto.encode("utf-8")), filename=f"transcript-{interaction.channel.name}.txt")

        conn = sqlite3.connect(database.DB_NAME)
        cursor = conn.cursor()
        cursor.execute("SELECT user_id, staff_id, categoria FROM tickets WHERE channel_id = ?", (interaction.channel.id,))
        t_data = cursor.fetchone()
        cursor.execute("SELECT SUM(valor_bruto), SUM(lucro_casa), SUM(comissao_atendente) FROM financeiro WHERE ticket_channel = ?", (interaction.channel.id,))
        fin_data = cursor.fetchone()
        conn.close()

        cfg = database.get_config(interaction.guild.id)
        if cfg.get("log_channel_id"):
            log_channel = interaction.guild.get_channel(cfg["log_channel_id"])
            if log_channel:
                embed_log = discord.Embed(title="📑 Ticket Finalizado", color=discord.Color.orange(), timestamp=datetime.datetime.now())
                embed_log.add_field(name="Canal", value=interaction.channel.name, inline=True)
                embed_log.add_field(name="Categoria", value=t_data[2] if t_data else "N/A", inline=True)
                embed_log.add_field(name="Cliente", value=f"<@{t_data[0]}>" if t_data else "Desconhecido", inline=True)
                embed_log.add_field(name="Atendente", value=f"<@{t_data[1]}>" if (t_data and t_data[1]) else "Ninguém assumiu", inline=True)
                embed_log.add_field(name="Receita Bruta", value=f"R$ {(fin_data[0] or 0.0):.2f}", inline=True)
                embed_log.add_field(name="Lucro Casa", value=f"R$ {(fin_data[1] or 0.0):.2f}", inline=True)
                await log_channel.send(embed=embed_log, file=arquivo)

        await discord.utils.sleep_until(discord.utils.utcnow() + datetime.timedelta(seconds=5))
        await interaction.channel.delete()

# --- MENU DINÂMICO DE CATEGORIAS ---
class SelectCategoria(discord.ui.Select):
    def __init__(self, guild_id: int):
        cats = database.get_categorias(guild_id)
        if not cats:
            options = [
                discord.SelectOption(label="Atendimento Geral", value="geral", description="Abrir atendimento com a equipe", emoji="📩")
            ]
        else:
            options = []
            for c in cats[:25]:
                options.append(
                    discord.SelectOption(
                        label=c["nome"][:100],
                        value=str(c["id"]),
                        description=(c["descricao"] or "")[:100],
                        emoji=c["emoji"] if c["emoji"] else None
                    )
                )
        super().__init__(placeholder="Selecione o motivo do atendimento...", min_values=1, max_values=1, options=options, custom_id=f"select_ticket_{guild_id}")

    async def callback(self, interaction: discord.Interaction):
        escolha = self.values[0]
        cfg = database.get_config(interaction.guild.id)

        cat_nome = "Atendimento Geral"
        discord_cat_id = cfg.get("default_category_id")
        cargo_especifico_id = None

        if escolha != "geral":
            cats = database.get_categorias(interaction.guild.id)
            encontrada = next((c for c in cats if str(c["id"]) == escolha), None)
            if encontrada:
                cat_nome = encontrada["nome"]
                if encontrada["discord_cat_id"]:
                    discord_cat_id = encontrada["discord_cat_id"]
                if encontrada["cargo_especifico_id"]:
                    cargo_especifico_id = encontrada["cargo_especifico_id"]

        category = interaction.guild.get_channel(discord_cat_id) if discord_cat_id else None
        staff_role = interaction.guild.get_role(cfg["staff_role_id"]) if cfg.get("staff_role_id") else None
        extra_role = interaction.guild.get_role(cargo_especifico_id) if cargo_especifico_id else None

        overwrites = {
            interaction.guild.default_role: discord.PermissionOverwrite(read_messages=False),
            interaction.user: discord.PermissionOverwrite(read_messages=True, send_messages=True, attach_files=True),
            interaction.guild.me: discord.PermissionOverwrite(read_messages=True, send_messages=True)
        }
        if staff_role:
            overwrites[staff_role] = discord.PermissionOverwrite(read_messages=True, send_messages=True)
        if extra_role:
            overwrites[extra_role] = discord.PermissionOverwrite(read_messages=True, send_messages=True)

        canal = await interaction.guild.create_text_channel(
            name=f"ticket-{interaction.user.name}",
            category=category,
            overwrites=overwrites
        )

        conn = sqlite3.connect(database.DB_NAME)
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO tickets (channel_id, guild_id, user_id, staff_id, categoria, status) VALUES (?, ?, ?, ?, ?, ?)",
            (canal.id, interaction.guild.id, interaction.user.id, None, cat_nome, "aberto")
        )
        conn.commit()
        conn.close()

        mencoes = [interaction.user.mention]
        if extra_role:
            mencoes.append(extra_role.mention)
        elif staff_role:
            mencoes.append(staff_role.mention)

        embed = discord.Embed(
            title=f"🎫 {cat_nome}",
            description=f"Olá {interaction.user.mention}, descreva o que você precisa e aguarde nossa equipe.",
            color=parse_cor(cfg.get("painel_cor", "#2b2d31"))
        )
        await canal.send(content=" ".join(mencoes), embed=embed, view=ControlesTicketView())
        await interaction.response.send_message(f"✅ Ticket criado: {canal.mention}", ephemeral=True)

class PainelTicketView(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=None)
        self.add_item(SelectCategoria(guild_id))

# --- COMANDOS DE PERSONALIZAÇÃO E GESTÃO ---
@bot.tree.command(name="config_cargos_canais", description="Define cargos, logs, categoria padrão e % de comissão")
@app_commands.checks.has_permissions(administrator=True)
async def config_cargos_canais(
    interaction: discord.Interaction,
    cargo_staff: discord.Role,
    canal_logs_tickets: discord.TextChannel,
    categoria_padrao: discord.CategoryChannel,
    canal_logs_financeiro: discord.TextChannel = None,
    porcentagem_comissao_staff: float = 0.0
):
    database.update_config(
        interaction.guild.id,
        staff_role_id=cargo_staff.id,
        log_channel_id=canal_logs_tickets.id,
        default_category_id=categoria_padrao.id,
        finance_log_id=canal_logs_financeiro.id if canal_logs_financeiro else None,
        comissao_staff=porcentagem_comissao_staff
    )
    await interaction.response.send_message(
        f"✅ **Configurações salvas!**\n"
        f"• **Staff:** {cargo_staff.mention}\n"
        f"• **Logs Tickets:** {canal_logs_tickets.mention}\n"
        f"• **Logs Financeiro:** {canal_logs_financeiro.mention if canal_logs_financeiro else 'Mesmo do ticket'}\n"
        f"• **Categoria Padrão:** {categoria_padrao.name}\n"
        f"• **Comissão automática Staff:** `{porcentagem_comissao_staff}%`",
        ephemeral=True
    )

@bot.tree.command(name="personalizar_painel", description="Edita título, descrição, cor, banner e logo do painel")
@app_commands.checks.has_permissions(administrator=True)
async def personalizar_painel(interaction: discord.Interaction):
    await interaction.response.send_modal(ModalVisualPainel())

@bot.tree.command(name="add_categoria", description="Adiciona uma opção personalizada no menu de tickets")
@app_commands.checks.has_permissions(administrator=True)
async def add_categoria(
    interaction: discord.Interaction,
    nome: str,
    descricao: str,
    emoji: str = "🎫",
    categoria_discord: discord.CategoryChannel = None,
    cargo_responsavel: discord.Role = None
):
    database.add_categoria(
        interaction.guild.id,
        nome,
        descricao,
        emoji,
        categoria_discord.id if categoria_discord else None,
        cargo_responsavel.id if cargo_responsavel else None
    )
    bot.add_view(PainelTicketView(interaction.guild.id))
    await interaction.response.send_message(f"✅ Categoria **{emoji} {nome}** adicionada ao menu! Reenvie o `/painel` para atualizar o menu.", ephemeral=True)

@bot.tree.command(name="listar_categorias", description="Lista e remove categorias personalizadas")
@app_commands.checks.has_permissions(administrator=True)
async def listar_categorias(interaction: discord.Interaction, remover_id: int = None):
    if remover_id is not None:
        ok = database.remove_categoria(interaction.guild.id, remover_id)
        if ok:
            return await interaction.response.send_message(f"🗑️ Categoria ID `{remover_id}` removida!", ephemeral=True)
        return await interaction.response.send_message("❌ ID não encontrado.", ephemeral=True)

    cats = database.get_categorias(interaction.guild.id)
    if not cats:
        return await interaction.response.send_message("Nenhuma categoria personalizada criada ainda. Use `/add_categoria`.", ephemeral=True)

    linhas = [f"`ID {c['id']}` • {c['emoji']} **{c['nome']}** — {c['descricao']}" for c in cats]
    await interaction.response.send_message("\n".join(linhas), ephemeral=True)

@bot.tree.command(name="painel", description="Envia o painel personalizado no canal atual")
@app_commands.checks.has_permissions(administrator=True)
async def painel(interaction: discord.Interaction):
    cfg = database.get_config(interaction.guild.id)
    embed = discord.Embed(
        title=cfg["painel_titulo"],
        description=cfg["painel_desc"],
        color=parse_cor(cfg["painel_cor"])
    )
    if cfg.get("painel_banner"):
        embed.set_image(url=cfg["painel_banner"])
    if cfg.get("painel_thumb"):
        embed.set_thumbnail(url=cfg["painel_thumb"])

    view = PainelTicketView(interaction.guild.id)
    bot.add_view(view)
    await interaction.channel.send(embed=embed, view=view)
    await interaction.response.send_message("✅ Painel enviado!", ephemeral=True)

@bot.tree.command(name="add_usuario", description="Adiciona um usuário ao ticket atual")
async def add_usuario(interaction: discord.Interaction, membro: discord.Member):
    cfg = database.get_config(interaction.guild.id)
    if not tem_perm_staff(interaction.user, cfg):
        return await interaction.response.send_message("❌ Sem permissão.", ephemeral=True)
    await interaction.channel.set_permissions(membro, read_messages=True, send_messages=True, attach_files=True)
    await interaction.response.send_message(f"✅ {membro.mention} foi adicionado ao ticket.")

@bot.tree.command(name="receita", description="Mostra receita, lucro e comissão de um atendente")
async def receita(interaction: discord.Interaction, membro: discord.Member = None):
    alvo = membro or interaction.user
    qtd, bruto, lucro_casa, comissao = database.get_stats_staff(interaction.guild.id, alvo.id)

    embed = discord.Embed(title=f"📊 Financeiro — {alvo.display_name}", color=discord.Color.gold())
    embed.add_field(name="Vendas / Tickets", value=f"`{qtd}`", inline=True)
    embed.add_field(name="Receita Movimentada", value=f"`R$ {bruto:.2f}`", inline=True)
    embed.add_field(name="Lucro da Casa", value=f"`R$ {lucro_casa:.2f}`", inline=True)
    if comissao > 0:
        embed.add_field(name="Comissão do Atendente", value=f"`R$ {comissao:.2f}`", inline=True)
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="ranking", description="Top 10 atendentes que mais geraram receita")
async def ranking(interaction: discord.Interaction):
    rows = database.get_ranking(interaction.guild.id)
    if not rows:
        return await interaction.response.send_message("Nenhuma venda registrada ainda.", ephemeral=True)

    linhas = []
    for idx, (staff_id, qtd, bruto, lucro, comissao) in enumerate(rows, start=1):
        linhas.append(f"**{idx}.** <@{staff_id}> — `{qtd}` vendas | Bruto: **R$ {bruto:.2f}** | Lucro: **R$ {lucro:.2f}**")

    embed = discord.Embed(title="🏆 Ranking de Atendimento & Receita", description="\n".join(linhas), color=discord.Color.gold())
    await interaction.response.send_message(embed=embed)

if not TOKEN:
    raise ValueError("Erro: A variável de ambiente TOKEN não foi configurada!")

bot.run(TOKEN)
