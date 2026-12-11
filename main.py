import os
import threading
import asyncio
import discord
from discord.ext import commands
from discord import app_commands
from flask import Flask
import sqlite3
import io
import datetime
import database

# --- Servidor Flask em background para UptimeRobot ---
web_app = Flask(__name__)


@web_app.route("/")
def home():
    return "Bot de Tickets online!", 200


def iniciar_flask():
    porta = int(os.getenv("PORT", "8080"))
    web_app.run(host="0.0.0.0", port=porta, use_reloader=False)


TOKEN = os.getenv("TOKEN") or os.getenv("DISCORD_TOKEN")

CORES_PRONTAS = {
    "azul": ("🔵 Azul Elétrico", "#1E6BFF"),
    "vermelho": ("🔴 Vermelho", "#E63946"),
    "verde": ("🟢 Verde Neon", "#2ECC71"),
    "roxo": ("🟣 Roxo", "#9B59B6"),
    "dourado": ("🟡 Dourado", "#F1C40F"),
    "laranja": ("🟠 Laranja", "#E67E22"),
    "ciano": ("🩵 Ciano", "#00D4FF"),
    "escuro": ("⚫ Cinza Escuro", "#2B2D31"),
}


def parse_cor(valor_cor: str) -> discord.Color:
    if not valor_cor:
        return discord.Color.from_str("#1E6BFF")
    chave = valor_cor.strip().lower()
    if chave in CORES_PRONTAS:
        return discord.Color.from_str(CORES_PRONTAS[chave][1])
    try:
        limpo = valor_cor.strip().lstrip("#")
        return discord.Color(int(limpo, 16))
    except Exception:
        return discord.Color.from_str("#1E6BFF")


def nome_cor_atual(hex_str: str) -> str:
    if not hex_str:
        return "🔵 Azul Elétrico"
    alvo = hex_str.strip().upper()
    for _, (nome, hx) in CORES_PRONTAS.items():
        if hx.upper() == alvo:
            return nome
    return f"🎨 {alvo}"


def tem_perm_staff(member: discord.Member, cfg: dict) -> bool:
    if member.guild_permissions.administrator:
        return True
    role_ids = [r.id for r in member.roles]
    if cfg.get("staff_role_id") and cfg["staff_role_id"] in role_ids:
        return True
    if cfg.get("admin_role_id") and cfg["admin_role_id"] in role_ids:
        return True
    return False


def formatar_numero_ticket(channel_id: int) -> str:
    return f"#{abs(channel_id) % 10000:04d}"


class BotTickets(commands.Bot):
    def __init__(self):
        intents = discord.Intents.all()
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        database.init_db()
        self.add_view(ControlesTicketView())
        conn = sqlite3.connect(database.DB_NAME)
        cursor = conn.cursor()
        cursor.execute("SELECT guild_id FROM config")
        for (gid,) in cursor.fetchall():
            self.add_view(PainelClienteView(gid))
        conn.close()
        await self.tree.sync()
        print("Sistema unificado em /painel online!")


bot = BotTickets()


def montar_embed_cliente(cfg: dict) -> discord.Embed:
    titulo = cfg.get("painel_titulo") or "🎫 Central de Suporte"
    desc = cfg.get("painel_desc") or "Precisa de ajuda? Selecione uma opção abaixo para abrir um ticket."
    cor = parse_cor(cfg.get("painel_cor") or "#1E6BFF")
    embed = discord.Embed(title=titulo, description=desc, color=cor)
    if cfg.get("painel_thumb"):
        embed.set_thumbnail(url=cfg["painel_thumb"])
    if cfg.get("painel_banner"):
        embed.set_image(url=cfg["painel_banner"])
    return embed


def montar_embed_ticket_aberto(
    guild: discord.Guild,
    cfg: dict,
    cliente: discord.Member,
    categoria_nome: str,
    channel_id: int,
    staff_id: int | None = None,
) -> discord.Embed:
    num_curto = abs(channel_id) % 1000
    num_resumo = formatar_numero_ticket(channel_id)
    cor = parse_cor(cfg.get("painel_cor") or "#1E6BFF")

    linha_atendente = f"\nAtendente: <@{staff_id}>" if staff_id else ""
    descricao = (
        f"# 🎫 Ticket #{num_curto}\n"
        f"Olá {cliente.mention}! Descreva seu problema detalhadamente.\n"
        f"E depois aguarde um dos membros da equipe de suporte lhe atender!\n\n"
        f"Abriu o ticket em um horário de pico ou madrugada? Pode ser que demore um pouco mais para você ser atendido!\n\n"
        f"{cliente.mention}\n\n"
        f"**Resumo do ticket**\n"
        f"Número: `{num_resumo}`\n"
        f"Categoria: `{categoria_nome.lower()}`\n"
        f"Cliente: {cliente.mention}{linha_atendente}"
    )

    embed = discord.Embed(description=descricao, color=cor)
    if cfg.get("painel_thumb"):
        embed.set_thumbnail(url=cfg["painel_thumb"])
    if cfg.get("painel_banner"):
        embed.set_image(url=cfg["painel_banner"])
    return embed


def montar_embed_central(guild: discord.Guild, cfg: dict) -> discord.Embed:
    cats = database.get_categorias(guild.id)
    staff_role = guild.get_role(cfg["staff_role_id"]) if cfg.get("staff_role_id") else None
    log_chan = guild.get_channel(cfg["log_channel_id"]) if cfg.get("log_channel_id") else None
    fin_chan = guild.get_channel(cfg["finance_log_id"]) if cfg.get("finance_log_id") else None
    cat_padrao = guild.get_channel(cfg["default_category_id"]) if cfg.get("default_category_id") else None
    taxa_org = cfg.get("taxa_fixa_org", 0.0) or 0.0
    topicos_ativos = sum(1 for c in cats if c.get("topico_channel_id"))

    nome_painel = cfg.get("painel_titulo") or "Central de Suporte"
    embed = discord.Embed(
        title=f"🎛️ Central de Controle • {nome_painel}",
        description=(
            "✨ *Gerenciamento visual do sistema de atendimento.*\n\n"
            "• **Status:** ✅ Ativo\n"
            f"• **Cor:** `{nome_cor_atual(cfg.get('painel_cor'))}`\n"
            f"• **Categorias:** `{len(cats)}` ativas (`{topicos_ativos}` em Modo Tópico)\n"
            f"• **Staff:** {staff_role.mention if staff_role else '`Não configurado`'}\n"
            f"• **Logs:** {log_chan.mention if log_chan else '`Não configurado`'} • **Financeiro:** {fin_chan.mention if fin_chan else '`Mesmo dos logs`'}\n"
            f"• **Categoria Padrão:** `{cat_padrao.name if cat_padrao else 'Sem categoria'}`\n"
            f"• **Taxa Fixa Org:** `R$ {taxa_org:.2f}` / ticket assumido"
        ),
        color=parse_cor(cfg.get("painel_cor") or "#1E6BFF"),
    )
    if cfg.get("painel_thumb"):
        embed.set_thumbnail(url=cfg["painel_thumb"])
    return embed


def montar_embed_logs(guild: discord.Guild, cfg: dict) -> discord.Embed:
    log_chan = guild.get_channel(cfg["log_channel_id"]) if cfg.get("log_channel_id") else None
    fin_chan = guild.get_channel(cfg["finance_log_id"]) if cfg.get("finance_log_id") else None
    return discord.Embed(
        title="✉️ Configuração de Logs",
        description=(
            "Defina os canais de registro de tickets e taxa da org.\n\n"
            f"• **Logs Gerais:** {log_chan.mention if log_chan else '`Não configurado`'}\n"
            f"• **Logs Financeiros:** {fin_chan.mention if fin_chan else '`Usa o canal de Logs Gerais`'}"
        ),
        color=discord.Color.blurple(),
    )


def montar_embed_tipos(guild: discord.Guild, cfg: dict) -> discord.Embed:
    cats = database.get_categorias(guild.id)
    if not cats:
        lista_txt = "*Nenhum tipo de ticket configurado ainda. Clique em **+ Adicionar Tipo**.*"
    else:
        linhas = []
        for c in cats:
            if c.get("topico_channel_id"):
                modo_txt = f" • 🧵 Tópico em <#{c['topico_channel_id']}>"
            elif c.get("discord_cat_id"):
                modo_txt = f" • 📁 Canal em <#{c['discord_cat_id']}>"
            else:
                modo_txt = " • 📁 Canal padrão"
            cargo_txt = f" • Cargo: <@&{c['cargo_especifico_id']}>" if c.get("cargo_especifico_id") else ""
            linhas.append(f"`#{c['id']}` {c['emoji'] or '🎫'} **{c['nome']}** — {c['descricao'] or 'Sem descrição'}{modo_txt}{cargo_txt}")
        lista_txt = "\n".join(linhas)

    return discord.Embed(
        title="📁 Tipos de Ticket & Modo Tópico",
        description=(
            f"**Total:** `{len(cats)}` tipos\n"
            f"*Selecione o tipo no 1º menu e o canal de tópicos no 2º menu.*\n\n"
            f"{lista_txt}"
        ),
        color=discord.Color.blurple(),
    )


# --- MODAIS ---
class ModalNomePainel(discord.ui.Modal, title="Nome / Título do Painel"):
    nome = discord.ui.TextInput(label="Título exibido no topo do painel", max_length=100, required=True)

    def __init__(self, cfg: dict):
        super().__init__()
        self.nome.default = cfg.get("painel_titulo") or "🎫 Central de Suporte"

    async def on_submit(self, interaction: discord.Interaction):
        database.update_config(interaction.guild.id, painel_titulo=self.nome.value.strip())
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.edit_message(embed=montar_embed_central(interaction.guild, cfg), view=CentralControleView(interaction.guild.id))


class ModalAparenciaTextos(discord.ui.Modal, title="Descrição e Imagens do Painel"):
    descricao = discord.ui.TextInput(
        label="Descrição do painel",
        style=discord.TextStyle.paragraph,
        max_length=1500,
        required=True,
    )
    thumb = discord.ui.TextInput(
        label="URL da Logo / Thumbnail",
        placeholder="https://... (vazio remove ou mantém)",
        max_length=500,
        required=False,
    )
    banner = discord.ui.TextInput(
        label="URL do Banner Grande",
        placeholder="https://... (vazio remove ou mantém)",
        max_length=500,
        required=False,
    )

    def __init__(self, cfg: dict):
        super().__init__()
        self.descricao.default = cfg.get("painel_desc") or "Precisa de ajuda? Selecione uma opção abaixo para abrir um ticket."
        self.thumb.default = cfg.get("painel_thumb") or ""
        self.banner.default = cfg.get("painel_banner") or ""

    async def on_submit(self, interaction: discord.Interaction):
        desc_fmt = self.descricao.value.replace("\\n", "\n")
        database.update_config(
            interaction.guild.id,
            painel_desc=desc_fmt,
            painel_thumb=self.thumb.value.strip(),
            painel_banner=self.banner.value.strip(),
        )
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.edit_message(embed=montar_embed_aparencia(cfg), view=AparenciaView(interaction.guild.id))


class ModalTaxaFixaOrg(discord.ui.Modal, title="Taxa Fixa da Org por Ticket"):
    valor_taxa = discord.ui.TextInput(
        label="Taxa fixa da org (R$) por ticket fechado",
        placeholder="Ex: 5.00 ou 10.50 (0 desativa)",
        max_length=10,
        required=True,
    )

    def __init__(self, cfg: dict):
        super().__init__()
        self.valor_taxa.default = f"{float(cfg.get('taxa_fixa_org', 0.0) or 0.0):.2f}"

    async def on_submit(self, interaction: discord.Interaction):
        try:
            taxa = float(self.valor_taxa.value.replace(",", "."))
            if taxa < 0:
                raise ValueError()
        except ValueError:
            return await interaction.response.send_message("❌ Digite um valor válido maior ou igual a 0 (ex: 5.00).", ephemeral=True)

        database.update_config(interaction.guild.id, taxa_fixa_org=round(taxa, 2))
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.edit_message(embed=montar_embed_central(interaction.guild, cfg), view=CentralControleView(interaction.guild.id))


class ModalAddTipo(discord.ui.Modal, title="Adicionar Tipo de Ticket"):
    nome = discord.ui.TextInput(label="Nome da opção (Ex: Suporte)", max_length=80, required=True)
    descricao = discord.ui.TextInput(label="Descrição curta", placeholder="Ex: Abrir atendimento com a equipe", max_length=100, required=False)
    emoji = discord.ui.TextInput(label="Emoji (Ex: 💰, 🛠️, 🎫)", placeholder="🎫", max_length=10, required=False)

    async def on_submit(self, interaction: discord.Interaction):
        cfg = database.get_config(interaction.guild.id)
        database.add_categoria(
            interaction.guild.id,
            self.nome.value.strip(),
            self.descricao.value.strip() or "Abrir atendimento",
            self.emoji.value.strip() or "🎫",
            cfg.get("default_category_id"),
            cfg.get("staff_role_id"),
            None,
        )
        bot.add_view(PainelClienteView(interaction.guild.id))
        await interaction.response.edit_message(embed=montar_embed_tipos(interaction.guild, cfg), view=TiposTicketView(interaction.guild.id))


class ModalRemoverTipo(discord.ui.Modal, title="Remover Tipo de Ticket"):
    tipo_id = discord.ui.TextInput(label="ID do tipo (veja na lista acima, ex: 1)", max_length=10, required=True)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            cid = int(self.tipo_id.value.strip())
        except ValueError:
            return await interaction.response.send_message("❌ Digite o número do ID.", ephemeral=True)

        database.remove_categoria(interaction.guild.id, cid)
        cfg = database.get_config(interaction.guild.id)
        bot.add_view(PainelClienteView(interaction.guild.id))
        await interaction.response.edit_message(embed=montar_embed_tipos(interaction.guild, cfg), view=TiposTicketView(interaction.guild.id))


class ModalRenomearTicket(discord.ui.Modal, title="Renomear Ticket"):
    novo_nome = discord.ui.TextInput(label="Novo nome", placeholder="ex: suporte-cliente", max_length=90, required=True)

    async def on_submit(self, interaction: discord.Interaction):
        nome_limpo = self.novo_nome.value.strip().lower().replace(" ", "-")
        try:
            await interaction.channel.edit(name=nome_limpo)
            await interaction.response.send_message(f"✅ Nome atualizado para `{nome_limpo}`.", ephemeral=True)
        except discord.Forbidden:
            await interaction.response.send_message("❌ Sem permissão para renomear aqui.", ephemeral=True)


class ModalAdicionarPessoaTicket(discord.ui.Modal, title="Adicionar Pessoa ao Ticket"):
    user_id_input = discord.ui.TextInput(label="ID do usuário", placeholder="Cole o ID numérico do membro", max_length=25, required=True)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            uid = int(self.user_id_input.value.strip())
            membro = interaction.guild.get_member(uid) or await interaction.guild.fetch_member(uid)
        except Exception:
            return await interaction.response.send_message("❌ Membro não encontrado neste servidor.", ephemeral=True)

        if isinstance(interaction.channel, discord.Thread):
            await interaction.channel.add_user(membro)
        else:
            await interaction.channel.set_permissions(membro, read_messages=True, send_messages=True, attach_files=True)
        await interaction.response.send_message(f"✅ {membro.mention} foi adicionado ao ticket.")


class ModalVenda(discord.ui.Modal, title="Registrar Lançamento Manual"):
    lucro_org_input = discord.ui.TextInput(label="Valor da Org / Taxa (Ex: 5.00)", placeholder="5.00", required=True)
    observacao_input = discord.ui.TextInput(label="Observação (Ex: Ticket extra)", placeholder="Opcional", max_length=120, required=False)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            valor_org = float(self.lucro_org_input.value.replace(",", "."))
            if valor_org < 0:
                raise ValueError()
        except ValueError:
            return await interaction.response.send_message("❌ Digite um valor válido (ex: 5.00).", ephemeral=True)

        conn = sqlite3.connect(database.DB_NAME)
        cursor = conn.cursor()
        cursor.execute("SELECT staff_id FROM tickets WHERE channel_id = ?", (interaction.channel.id,))
        res = cursor.fetchone()
        conn.close()

        staff_id = res[0] if (res and res[0]) else interaction.user.id
        database.registrar_venda(interaction.guild.id, staff_id, interaction.channel.id, 0.0, round(valor_org, 2), 0.0)

        embed = discord.Embed(title="💰 Lançamento da Org Registrado!", color=discord.Color.green())
        embed.add_field(name="Atendente", value=f"<@{staff_id}>", inline=True)
        embed.add_field(name="Valor da Org", value=f"R$ {valor_org:.2f}", inline=True)
        if self.observacao_input.value.strip():
            embed.add_field(name="Observação", value=self.observacao_input.value.strip(), inline=False)

        await interaction.response.send_message(embed=embed)

        cfg = database.get_config(interaction.guild.id)
        destino_fin = cfg.get("finance_log_id") or cfg.get("log_channel_id")
        if destino_fin:
            chan = interaction.guild.get_channel(destino_fin)
            if chan and chan.id != interaction.channel.id:
                embed_log = embed.copy()
                embed_log.set_footer(text=f"Ticket: {interaction.channel.name}")
                await chan.send(embed=embed_log)


# --- TELAS SECUNDÁRIAS DA CENTRAL DE CONTROLE ---
def montar_embed_aparencia(cfg: dict) -> discord.Embed:
    return discord.Embed(
        title="🎨 Aparência do Painel",
        description=(
            f"• **Cor:** `{nome_cor_atual(cfg.get('painel_cor'))}`\n"
            f"• **Título:** {cfg.get('painel_titulo') or '🎫 Central de Suporte'}\n"
            f"• **Logo:** {'Configurada ✅' if cfg.get('painel_thumb') else 'Não definida'}\n"
            f"• **Banner:** {'Configurado ✅' if cfg.get('painel_banner') else 'Não definido'}"
        ),
        color=parse_cor(cfg.get("painel_cor") or "#1E6BFF"),
    )


class SelectCorDropdown(discord.ui.Select):
    def __init__(self, guild_id: int):
        options = [
            discord.SelectOption(label="Azul Elétrico", value="azul", emoji="🔵"),
            discord.SelectOption(label="Vermelho", value="vermelho", emoji="🔴"),
            discord.SelectOption(label="Verde Neon", value="verde", emoji="🟢"),
            discord.SelectOption(label="Roxo", value="roxo", emoji="🟣"),
            discord.SelectOption(label="Dourado", value="dourado", emoji="🟡"),
            discord.SelectOption(label="Laranja", value="laranja", emoji="🟠"),
            discord.SelectOption(label="Ciano", value="ciano", emoji="🩵"),
            discord.SelectOption(label="Cinza Escuro", value="escuro", emoji="⚫"),
        ]
        super().__init__(placeholder="🎨 Escolher cor pronta...", options=options, row=0)

    async def callback(self, interaction: discord.Interaction):
        _, hex_cor = CORES_PRONTAS[self.values[0]]
        database.update_config(interaction.guild.id, painel_cor=hex_cor)
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.edit_message(embed=montar_embed_aparencia(cfg), view=AparenciaView(interaction.guild.id))


class AparenciaView(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.add_item(SelectCorDropdown(guild_id))

    @discord.ui.button(label="Textos & Imagens", style=discord.ButtonStyle.primary, emoji="✏️", row=1)
    async def textos(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.send_modal(ModalAparenciaTextos(cfg))

    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, emoji="⬅️", row=1)
    async def voltar(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.edit_message(embed=montar_embed_central(interaction.guild, cfg), view=CentralControleView(interaction.guild.id))


class SelectCargoStaffDropdown(discord.ui.RoleSelect):
    def __init__(self):
        super().__init__(placeholder="👤 Selecionar cargo de Staff...", min_values=1, max_values=1, row=0)

    async def callback(self, interaction: discord.Interaction):
        cargo = self.values[0]
        database.update_config(interaction.guild.id, staff_role_id=cargo.id)
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.edit_message(embed=montar_embed_central(interaction.guild, cfg), view=CentralControleView(interaction.guild.id))


class CargosStaffView(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.add_item(SelectCargoStaffDropdown())

    @discord.ui.button(label="Taxa Fixa R$", style=discord.ButtonStyle.success, emoji="💸", row=1)
    async def taxa_fixa(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.send_modal(ModalTaxaFixaOrg(cfg))

    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, emoji="⬅️", row=1)
    async def voltar(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.edit_message(embed=montar_embed_central(interaction.guild, cfg), view=CentralControleView(interaction.guild.id))


class SelectCategoriaDiscordDropdown(discord.ui.ChannelSelect):
    def __init__(self):
        super().__init__(
            placeholder="📁 Selecionar categoria padrão para canais...",
            channel_types=[discord.ChannelType.category],
            min_values=1,
            max_values=1,
            row=0,
        )

    async def callback(self, interaction: discord.Interaction):
        cat = self.values[0]
        database.update_config(interaction.guild.id, default_category_id=cat.id)
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.edit_message(embed=montar_embed_central(interaction.guild, cfg), view=CentralControleView(interaction.guild.id))


class DestinosView(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=300)
        self.add_item(SelectCategoriaDiscordDropdown())

    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, emoji="⬅️", row=1)
    async def voltar(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.edit_message(embed=montar_embed_central(interaction.guild, cfg), view=CentralControleView(interaction.guild.id))


class SelectLogGeralDropdown(discord.ui.ChannelSelect):
    def __init__(self):
        super().__init__(
            placeholder="📩 Selecionar canal de Logs Gerais...",
            channel_types=[discord.ChannelType.text],
            min_values=1,
            max_values=1,
            row=0,
        )

    async def callback(self, interaction: discord.Interaction):
        database.update_config(interaction.guild.id, log_channel_id=self.values[0].id)
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.edit_message(embed=montar_embed_logs(interaction.guild, cfg), view=LogsConfigView(interaction.guild.id))


class SelectLogFinanceiroDropdown(discord.ui.ChannelSelect):
    def __init__(self):
        super().__init__(
            placeholder="💰 Selecionar canal de Logs Financeiros...",
            channel_types=[discord.ChannelType.text],
            min_values=1,
            max_values=1,
            row=1,
        )

    async def callback(self, interaction: discord.Interaction):
        database.update_config(interaction.guild.id, finance_log_id=self.values[0].id)
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.edit_message(embed=montar_embed_logs(interaction.guild, cfg), view=LogsConfigView(interaction.guild.id))


class LogsConfigView(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=300)
        self.add_item(SelectLogGeralDropdown())
        self.add_item(SelectLogFinanceiroDropdown())

    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, emoji="⬅️", row=2)
    async def voltar(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.edit_message(embed=montar_embed_central(interaction.guild, cfg), view=CentralControleView(interaction.guild.id))


class SelectTipoAlvoTopico(discord.ui.Select):
    def __init__(self, guild_id: int, selecionado_id: int | None = None):
        cats = database.get_categorias(guild_id)
        if not cats:
            options = [discord.SelectOption(label="Crie um tipo primeiro", value="none", default=True)]
        else:
            options = [
                discord.SelectOption(
                    label=f"#{c['id']} • {c['nome']}"[:100],
                    value=str(c["id"]),
                    description="Modo Tópico" if c.get("topico_channel_id") else "Modo Canal",
                    default=(selecionado_id == c["id"]),
                )
                for c in cats[:25]
            ]
        super().__init__(
            placeholder="🧵 1. Escolha o tipo de ticket...",
            options=options,
            disabled=(not cats),
            row=0,
        )

    async def callback(self, interaction: discord.Interaction):
        if self.values[0] == "none":
            return await interaction.response.defer()
        tipo_id = int(self.values[0])
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.edit_message(
            embed=montar_embed_tipos(interaction.guild, cfg),
            view=TiposTicketView(interaction.guild.id, tipo_selecionado_id=tipo_id),
        )


class SelectCanalTopicoCategoria(discord.ui.ChannelSelect):
    def __init__(self, guild_id: int, tipo_selecionado_id: int | None):
        self.guild_id = guild_id
        self.tipo_selecionado_id = tipo_selecionado_id
        super().__init__(
            placeholder="🧵 2. Escolha o canal dos tópicos...",
            channel_types=[discord.ChannelType.text],
            min_values=1,
            max_values=1,
            row=1,
        )

    async def callback(self, interaction: discord.Interaction):
        cats = database.get_categorias(self.guild_id)
        if not cats:
            return await interaction.response.send_message("❌ Crie um tipo de ticket primeiro.", ephemeral=True)

        alvo_id = self.tipo_selecionado_id or cats[0]["id"]
        canal_escolhido = self.values[0]
        database.update_categoria_topico(self.guild_id, alvo_id, canal_escolhido.id)
        bot.add_view(PainelClienteView(self.guild_id))

        cfg = database.get_config(self.guild_id)
        await interaction.response.edit_message(
            embed=montar_embed_tipos(interaction.guild, cfg),
            view=TiposTicketView(self.guild_id, tipo_selecionado_id=alvo_id),
        )


class TiposTicketView(discord.ui.View):
    def __init__(self, guild_id: int, tipo_selecionado_id: int | None = None):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.tipo_selecionado_id = tipo_selecionado_id
        self.add_item(SelectTipoAlvoTopico(guild_id, tipo_selecionado_id))
        self.add_item(SelectCanalTopicoCategoria(guild_id, tipo_selecionado_id))

    @discord.ui.button(label="Adicionar", style=discord.ButtonStyle.success, emoji="➕", row=2)
    async def add_tipo(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ModalAddTipo())

    @discord.ui.button(label="Remover", style=discord.ButtonStyle.danger, emoji="🗑️", row=2)
    async def rem_tipo(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ModalRemoverTipo())

    @discord.ui.button(label="Modo Canal", style=discord.ButtonStyle.secondary, emoji="📁", row=2)
    async def modo_canal(self, interaction: discord.Interaction, button: discord.ui.Button):
        cats = database.get_categorias(self.guild_id)
        if cats:
            alvo_id = self.tipo_selecionado_id or cats[0]["id"]
            database.update_categoria_topico(self.guild_id, alvo_id, None)
            bot.add_view(PainelClienteView(self.guild_id))
        cfg = database.get_config(self.guild_id)
        await interaction.response.edit_message(
            embed=montar_embed_tipos(interaction.guild, cfg),
            view=TiposTicketView(self.guild_id, tipo_selecionado_id=self.tipo_selecionado_id),
        )

    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, emoji="⬅️", row=2)
    async def voltar(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.edit_message(embed=montar_embed_central(interaction.guild, cfg), view=CentralControleView(interaction.guild.id))


class CentralControleView(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=600)
        self.guild_id = guild_id

    @discord.ui.button(label="Nome", style=discord.ButtonStyle.secondary, emoji="🏷️", row=0)
    async def btn_nome(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.send_modal(ModalNomePainel(cfg))

    @discord.ui.button(label="Aparência", style=discord.ButtonStyle.primary, emoji="🎨", row=0)
    async def btn_aparencia(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.edit_message(embed=montar_embed_aparencia(cfg), view=AparenciaView(interaction.guild.id))

    @discord.ui.button(label="Tipos", style=discord.ButtonStyle.primary, emoji="📁", row=0)
    async def btn_tipos(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.edit_message(embed=montar_embed_tipos(interaction.guild, cfg), view=TiposTicketView(interaction.guild.id))

    @discord.ui.button(label="Staff & Taxa", style=discord.ButtonStyle.primary, emoji="👤", row=1)
    async def btn_cargos(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = database.get_config(interaction.guild.id)
        embed = discord.Embed(
            title="👤 Cargos Staff & Taxa da Org",
            description="Selecione o cargo que atende os tickets e configure a **Taxa Fixa da Org (R$)** por ticket assumido e fechado.",
            color=discord.Color.blurple(),
        )
        await interaction.response.edit_message(embed=embed, view=CargosStaffView(interaction.guild.id))

    @discord.ui.button(label="Logs", style=discord.ButtonStyle.primary, emoji="✉️", row=1)
    async def btn_logs(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.edit_message(embed=montar_embed_logs(interaction.guild, cfg), view=LogsConfigView(interaction.guild.id))

    @discord.ui.button(label="Destinos", style=discord.ButtonStyle.primary, emoji="📂", row=1)
    async def btn_destinos(self, interaction: discord.Interaction, button: discord.ui.Button):
        embed = discord.Embed(
            title="📂 Categoria de Destino",
            description="Escolha em qual categoria do servidor os novos tickets em canal devem ser criados.",
            color=discord.Color.blurple(),
        )
        await interaction.response.edit_message(embed=embed, view=DestinosView(interaction.guild.id))

    @discord.ui.button(label="Estatísticas", style=discord.ButtonStyle.secondary, emoji="📊", row=2)
    async def btn_stats(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = database.get_config(interaction.guild.id)
        taxa_atual = float(cfg.get("taxa_fixa_org", 0.0) or 0.0)
        rows = database.get_ranking(interaction.guild.id)
        if not rows:
            txt = f"**Taxa Fixa Atual:** `R$ {taxa_atual:.2f}` por ticket\n\nNenhum ticket assumido e finalizado registrado até agora."
        else:
            total_org = sum(float(r[3] or 0.0) for r in rows)
            total_tickets = sum(int(r[1] or 0) for r in rows)
            linhas = [
                f"**Taxa Fixa Atual:** `R$ {taxa_atual:.2f}` | **Tickets:** `{total_tickets}` | **Total Org:** **R$ {total_org:.2f}**\n"
            ]
            for idx, (staff_id, qtd, bruto, lucro_org, comissao) in enumerate(rows, start=1):
                linhas.append(f"**{idx}.** <@{staff_id}> — `{qtd}` tickets | Org: **R$ {(lucro_org or 0.0):.2f}**")
            txt = "\n".join(linhas)
        embed = discord.Embed(title="📊 Taxa da Org & Ranking Staff", description=txt, color=discord.Color.gold())
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @discord.ui.button(label="Enviar Painel", style=discord.ButtonStyle.success, emoji="🚀", row=2)
    async def btn_enviar(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = database.get_config(interaction.guild.id)
        view = PainelClienteView(interaction.guild.id)
        bot.add_view(view)
        await interaction.channel.send(embed=montar_embed_cliente(cfg), view=view)
        await interaction.response.send_message("✅ Painel enviado neste canal!", ephemeral=True)

    @discord.ui.button(label="Resetar", style=discord.ButtonStyle.danger, emoji="🗑️", row=2)
    async def btn_resetar(self, interaction: discord.Interaction, button: discord.ui.Button):
        database.update_config(
            interaction.guild.id,
            painel_titulo="🎫 Central de Suporte",
            painel_desc="Precisa de ajuda? Selecione uma opção abaixo para abrir um ticket.",
            painel_cor="#1E6BFF",
            painel_banner="",
            painel_thumb="",
        )
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.edit_message(embed=montar_embed_central(interaction.guild, cfg), view=CentralControleView(interaction.guild.id))


class CriarPainelInicialView(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=300)
        self.guild_id = guild_id

    @discord.ui.button(label="Criar Painel", style=discord.ButtonStyle.success, emoji="➕")
    async def criar_painel(self, interaction: discord.Interaction, button: discord.ui.Button):
        database.ensure_guild(interaction.guild.id)
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.edit_message(embed=montar_embed_central(interaction.guild, cfg), view=CentralControleView(interaction.guild.id))


# --- CONTROLES DENTRO DO TICKET (CANAL OU TÓPICO) ---
async def gerar_arquivo_transcript(channel: discord.abc.Messageable) -> discord.File:
    mensagens = []
    async for msg in channel.history(limit=500, oldest_first=True):
        hora = msg.created_at.strftime("%d/%m/%Y %H:%M")
        mensagens.append(f"[{hora}] {msg.author.name}: {msg.content}")
    texto = "\n".join(mensagens) or "Sem mensagens."
    nome_arq = getattr(channel, "name", "ticket")
    return discord.File(io.BytesIO(texto.encode("utf-8")), filename=f"transcript-{nome_arq}.txt")


class SelectAcoesEquipeTicket(discord.ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(label="Transcript", value="transcript", description="Gerar o histórico deste ticket", emoji="📄"),
            discord.SelectOption(label="Adicionar pessoa", value="add_pessoa", description="Liberar acesso para outro membro", emoji="➕"),
            discord.SelectOption(label="Renomear", value="renomear", description="Alterar o nome do canal ou tópico", emoji="✏️"),
            discord.SelectOption(label="Respostas rápidas", value="respostas_rapidas", description="Enviar uma resposta cadastrada", emoji="📋"),
            discord.SelectOption(label="Painel avançado", value="painel_avancado", description="Registrar lançamento manual da org", emoji="🛡️"),
        ]
        super().__init__(
            placeholder="Ações da equipe...",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="acoes_equipe_ticket",
            row=0,
        )

    async def callback(self, interaction: discord.Interaction):
        cfg = database.get_config(interaction.guild.id)
        if not tem_perm_staff(interaction.user, cfg):
            return await interaction.response.send_message("❌ Apenas a equipe pode usar Ações da equipe.", ephemeral=True)

        escolha = self.values[0]
        if escolha == "transcript":
            arquivo = await gerar_arquivo_transcript(interaction.channel)
            await interaction.response.send_message("📄 Histórico gerado:", file=arquivo, ephemeral=True)
        elif escolha == "add_pessoa":
            await interaction.response.send_modal(ModalAdicionarPessoaTicket())
        elif escolha == "renomear":
            await interaction.response.send_modal(ModalRenomearTicket())
        elif escolha == "respostas_rapidas":
            await interaction.response.send_message(
                "📋 **Respostas rápidas:**\n"
                "• *Por favor, envie o comprovante ou prints do ocorrido aqui no canal.*\n"
                "• *Seu atendimento foi iniciado. Como posso ajudar hoje?*",
                ephemeral=True,
            )
        elif escolha == "painel_avancado":
            await interaction.response.send_modal(ModalVenda())


class SelectAcoesUsuarioTicket(discord.ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(label="Informações do ticket", value="info_ticket", description="Ver categoria, status e atendente", emoji="ℹ️"),
            discord.SelectOption(label="Atualizar painel", value="atualizar_painel", description="Recarregar o estado atual do ticket", emoji="🔄"),
        ]
        super().__init__(
            placeholder="Ações do usuário...",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="acoes_usuario_ticket",
            row=1,
        )

    async def callback(self, interaction: discord.Interaction):
        escolha = self.values[0]
        conn = sqlite3.connect(database.DB_NAME)
        cursor = conn.cursor()
        cursor.execute("SELECT user_id, staff_id, categoria, status FROM tickets WHERE channel_id = ?", (interaction.channel.id,))
        row = cursor.fetchone()
        conn.close()

        cliente_id = row[0] if row else interaction.user.id
        staff_id = row[1] if (row and row[1]) else None
        categoria_nome = row[2] if (row and row[2]) else "suporte"
        status_txt = row[3] if (row and row[3]) else "aberto"

        if escolha == "info_ticket":
            embed = discord.Embed(title="ℹ️ Informações do ticket", color=discord.Color.blurple())
            embed.add_field(name="Número", value=f"`{formatar_numero_ticket(interaction.channel.id)}`", inline=True)
            embed.add_field(name="Categoria", value=f"`{categoria_nome}`", inline=True)
            embed.add_field(name="Status", value=f"`{status_txt}`", inline=True)
            embed.add_field(name="Cliente", value=f"<@{cliente_id}>", inline=True)
            embed.add_field(name="Atendente", value=f"<@{staff_id}>" if staff_id else "Aguardando", inline=True)
            await interaction.response.send_message(embed=embed, ephemeral=True)
        elif escolha == "atualizar_painel":
            cfg = database.get_config(interaction.guild.id)
            cliente = interaction.guild.get_member(cliente_id) or interaction.user
            novo_embed = montar_embed_ticket_aberto(
                interaction.guild, cfg, cliente, categoria_nome, interaction.channel.id, staff_id
            )
            await interaction.message.edit(embed=novo_embed, view=ControlesTicketView())
            await interaction.response.send_message("🔄 Painel atualizado.", ephemeral=True)


class ControlesTicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(SelectAcoesEquipeTicket())
        self.add_item(SelectAcoesUsuarioTicket())

    @discord.ui.button(label="Fechar", style=discord.ButtonStyle.danger, custom_id="fechar_ticket", emoji="🔒", row=2)
    async def fechar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("⏳ Gerando transcript e apagando em 3 segundos...")

        canal_alvo = interaction.channel
        canal_id = canal_alvo.id
        nome_canal = getattr(canal_alvo, "name", f"ticket-{canal_id}")

        arquivo = None
        try:
            arquivo = await gerar_arquivo_transcript(canal_alvo)
        except Exception:
            arquivo = None

        conn = sqlite3.connect(database.DB_NAME)
        cursor = conn.cursor()
        cursor.execute("SELECT user_id, staff_id, categoria FROM tickets WHERE channel_id = ?", (canal_id,))
        t_data = cursor.fetchone()
        cursor.execute("DELETE FROM tickets WHERE channel_id = ?", (canal_id,))
        conn.commit()
        conn.close()

        cliente_id = t_data[0] if t_data else None
        staff_id = t_data[1] if (t_data and t_data[1]) else None
        categoria_txt = t_data[2] if (t_data and t_data[2]) else "N/A"

        cfg = database.get_config(interaction.guild.id)
        taxa_org = float(cfg.get("taxa_fixa_org", 0.0) or 0.0)

        valor_contabilizado = 0.0
        if staff_id and taxa_org > 0:
            valor_contabilizado = database.registrar_taxa_ticket_finalizado(
                interaction.guild.id, staff_id, canal_id, taxa_org
            )

        if cfg.get("log_channel_id"):
            log_channel = interaction.guild.get_channel(cfg["log_channel_id"])
            if log_channel and log_channel.id != canal_id:
                try:
                    embed_log = discord.Embed(title="📑 Ticket Encerrado e Apagado", color=discord.Color.orange(), timestamp=datetime.datetime.now())
                    embed_log.add_field(name="Canal/Tópico", value=nome_canal, inline=True)
                    embed_log.add_field(name="Categoria", value=categoria_txt, inline=True)
                    embed_log.add_field(name="Cliente", value=f"<@{cliente_id}>" if cliente_id else "Desconhecido", inline=True)
                    embed_log.add_field(name="Atendente", value=f"<@{staff_id}>" if staff_id else "Não assumido", inline=True)
                    embed_log.add_field(
                        name="Taxa Fixa Org",
                        value=f"R$ {valor_contabilizado:.2f}" if staff_id else "R$ 0.00 (sem atendente)",
                        inline=True,
                    )
                    if arquivo:
                        await log_channel.send(embed=embed_log, file=arquivo)
                    else:
                        await log_channel.send(embed=embed_log)
                except Exception:
                    pass

        await asyncio.sleep(3)

        try:
            await canal_alvo.delete()
        except discord.Forbidden:
            try:
                await canal_alvo.send("❌ Sem permissão para apagar este ticket. Ative **Gerenciar Canais** / **Gerenciar Tópicos** para o bot.")
            except Exception:
                pass
        except discord.NotFound:
            pass

    @discord.ui.button(label="Assumir", style=discord.ButtonStyle.success, custom_id="assumir_ticket", emoji="🙋‍♂️", row=2)
    async def assumir(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = database.get_config(interaction.guild.id)
        if not tem_perm_staff(interaction.user, cfg):
            return await interaction.response.send_message("❌ Apenas a Staff pode assumir tickets!", ephemeral=True)

        conn = sqlite3.connect(database.DB_NAME)
        cursor = conn.cursor()
        cursor.execute("UPDATE tickets SET staff_id = ? WHERE channel_id = ?", (interaction.user.id, interaction.channel.id))
        cursor.execute("SELECT user_id, categoria FROM tickets WHERE channel_id = ?", (interaction.channel.id,))
        t_data = cursor.fetchone()
        conn.commit()
        conn.close()

        cliente_id = t_data[0] if t_data else interaction.user.id
        categoria_nome = t_data[1] if (t_data and t_data[1]) else "suporte"
        cliente = interaction.guild.get_member(cliente_id) or interaction.user

        try:
            if not isinstance(interaction.channel, discord.Thread):
                await interaction.channel.edit(topic=f"Atendido por: {interaction.user.name} ({interaction.user.id})")
        except discord.Forbidden:
            pass

        novo_embed = montar_embed_ticket_aberto(
            interaction.guild, cfg, cliente, categoria_nome, interaction.channel.id, interaction.user.id
        )
        await interaction.message.edit(embed=novo_embed, view=ControlesTicketView())
        await interaction.response.send_message(f"✅ {interaction.user.mention} assumiu este ticket!")

    @discord.ui.button(label="Sair", style=discord.ButtonStyle.secondary, custom_id="sair_ticket", emoji="🚪", row=2)
    async def sair(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            if isinstance(interaction.channel, discord.Thread):
                await interaction.channel.remove_user(interaction.user)
            else:
                await interaction.channel.set_permissions(interaction.user, read_messages=False, send_messages=False)
            await interaction.response.send_message("🚪 Você saiu deste ticket.", ephemeral=True)
        except discord.Forbidden:
            await interaction.response.send_message("❌ Sem permissão para remover você daqui.", ephemeral=True)


class SelectCategoriaCliente(discord.ui.Select):
    def __init__(self, guild_id: int):
        cats = database.get_categorias(guild_id)
        if not cats:
            options = [
                discord.SelectOption(label="Suporte Geral", value="geral", description="Abrir atendimento com a equipe", emoji="🎫")
            ]
        else:
            options = [
                discord.SelectOption(
                    label=c["nome"][:100],
                    value=str(c["id"]),
                    description=(c["descricao"] or "")[:100],
                    emoji=c["emoji"] if c["emoji"] else None,
                )
                for c in cats[:25]
            ]
        super().__init__(placeholder="Selecione a categoria do ticket...", min_values=1, max_values=1, options=options, custom_id=f"select_ticket_{guild_id}")

    async def callback(self, interaction: discord.Interaction):
        escolha = self.values[0]
        cfg = database.get_config(interaction.guild.id)

        cat_nome = "Suporte"
        discord_cat_id = cfg.get("default_category_id")
        cargo_especifico_id = None
        topico_channel_id = None

        if escolha != "geral":
            cats = database.get_categorias(interaction.guild.id)
            encontrada = next((c for c in cats if str(c["id"]) == escolha), None)
            if encontrada:
                cat_nome = encontrada["nome"]
                discord_cat_id = encontrada["discord_cat_id"] or discord_cat_id
                cargo_especifico_id = encontrada["cargo_especifico_id"]
                topico_channel_id = encontrada.get("topico_channel_id")

        staff_role = interaction.guild.get_role(cfg["staff_role_id"]) if cfg.get("staff_role_id") else None
        extra_role = interaction.guild.get_role(cargo_especifico_id) if cargo_especifico_id else None

        mencoes = []
        if extra_role:
            mencoes.append(extra_role.mention)
        elif staff_role:
            mencoes.append(staff_role.mention)

        if topico_channel_id:
            canal_base = interaction.guild.get_channel(topico_channel_id)
            if not isinstance(canal_base, discord.TextChannel):
                return await interaction.response.send_message(
                    "❌ O canal configurado para tópicos dessa categoria não foi encontrado ou não é um canal de texto.",
                    ephemeral=True,
                )

            nome_topico = f"ticket-{interaction.user.name}"[:95]
            try:
                topico = await canal_base.create_thread(
                    name=nome_topico,
                    type=discord.ChannelType.private_thread,
                    invitable=False,
                )
            except discord.Forbidden:
                return await interaction.response.send_message(
                    f"❌ Não tenho permissão para criar tópicos privados em {canal_base.mention}. Ative **Criar Tópicos Privados** e **Gerenciar Tópicos** para o bot.",
                    ephemeral=True,
                )

            try:
                await topico.add_user(interaction.user)
                if staff_role:
                    for m in staff_role.members[:15]:
                        await topico.add_user(m)
                if extra_role:
                    for m in extra_role.members[:15]:
                        await topico.add_user(m)
            except discord.Forbidden:
                pass

            conn = sqlite3.connect(database.DB_NAME)
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO tickets (channel_id, guild_id, user_id, staff_id, categoria, status) VALUES (?, ?, ?, ?, ?, ?)",
                (topico.id, interaction.guild.id, interaction.user.id, None, cat_nome, "aberto"),
            )
            conn.commit()
            conn.close()

            embed_ticket = montar_embed_ticket_aberto(
                interaction.guild, cfg, interaction.user, cat_nome, topico.id, None
            )
            await topico.send(content=" ".join(mencoes) if mencoes else None, embed=embed_ticket, view=ControlesTicketView())
            return await interaction.response.send_message(f"✅ Ticket aberto em tópico: {topico.mention}", ephemeral=True)

        category = interaction.guild.get_channel(discord_cat_id) if discord_cat_id else None
        overwrites = {
            interaction.guild.default_role: discord.PermissionOverwrite(read_messages=False),
            interaction.user: discord.PermissionOverwrite(read_messages=True, send_messages=True, attach_files=True),
            interaction.guild.me: discord.PermissionOverwrite(read_messages=True, send_messages=True),
        }
        if staff_role:
            overwrites[staff_role] = discord.PermissionOverwrite(read_messages=True, send_messages=True)
        if extra_role:
            overwrites[extra_role] = discord.PermissionOverwrite(read_messages=True, send_messages=True)

        try:
            canal = await interaction.guild.create_text_channel(
                name=f"ticket-{interaction.user.name}",
                category=category,
                overwrites=overwrites,
            )
        except discord.Forbidden:
            return await interaction.response.send_message(
                "❌ Não tenho permissão para **Criar/Gerenciar Canais** aqui. Ative **Gerenciar Canais** no cargo do bot e tente de novo.",
                ephemeral=True,
            )

        conn = sqlite3.connect(database.DB_NAME)
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO tickets (channel_id, guild_id, user_id, staff_id, categoria, status) VALUES (?, ?, ?, ?, ?, ?)",
            (canal.id, interaction.guild.id, interaction.user.id, None, cat_nome, "aberto"),
        )
        conn.commit()
        conn.close()

        embed_ticket = montar_embed_ticket_aberto(
            interaction.guild, cfg, interaction.user, cat_nome, canal.id, None
        )
        await canal.send(content=" ".join(mencoes) if mencoes else None, embed=embed_ticket, view=ControlesTicketView())
        await interaction.response.send_message(f"✅ Ticket criado: {canal.mention}", ephemeral=True)


class PainelClienteView(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=None)
        self.add_item(SelectCategoriaCliente(guild_id))


@bot.tree.command(name="painel", description="Abre a Central de Controle para configurar ou enviar o painel")
@app_commands.checks.has_permissions(administrator=True)
async def painel(interaction: discord.Interaction):
    cfg = database.get_config(interaction.guild.id)
    tem_config = bool(cfg.get("staff_role_id") or cfg.get("log_channel_id") or database.get_categorias(interaction.guild.id))

    if not tem_config:
        embed = discord.Embed(
            title="✖️ Criar Painel",
            description="Nenhum painel configurado para esse servidor.\n\nClique abaixo para abrir a **Central de Controle**.",
            color=discord.Color.red(),
        )
        await interaction.response.send_message(embed=embed, view=CriarPainelInicialView(interaction.guild.id), ephemeral=True)
    else:
        await interaction.response.send_message(
            embed=montar_embed_central(interaction.guild, cfg),
            view=CentralControleView(interaction.guild.id),
            ephemeral=True,
        )


@bot.tree.command(name="add_usuario", description="Adiciona um usuário ao ticket atual")
async def add_usuario(interaction: discord.Interaction, membro: discord.Member):
    cfg = database.get_config(interaction.guild.id)
    if not tem_perm_staff(interaction.user, cfg):
        return await interaction.response.send_message("❌ Sem permissão.", ephemeral=True)
    if isinstance(interaction.channel, discord.Thread):
        await interaction.channel.add_user(membro)
    else:
        await interaction.channel.set_permissions(membro, read_messages=True, send_messages=True, attach_files=True)
    await interaction.response.send_message(f"✅ {membro.mention} foi adicionado ao ticket.")


if __name__ == "__main__":
    if not TOKEN:
        raise ValueError("Erro: A variável de ambiente TOKEN (ou DISCORD_TOKEN) não foi configurada!")

    threading.Thread(target=iniciar_flask, daemon=True).start()
    bot.run(TOKEN)
