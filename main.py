import os
import threading
import asyncio
import sqlite3
import io
import datetime
import discord
from discord.ext import commands
from discord import app_commands, ui
from flask import Flask
import database

# --- Servidor Flask em background para UptimeRobot ---
web_app = Flask(__name__)


@web_app.route("/")
def home():
    return "Bot de Tickets V2 online!", 200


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


def parse_cor(valor_cor: str | None) -> discord.Color:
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


def nome_cor_atual(hex_str: str | None) -> str:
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


# --- Builders de Layout V2 ---
def montar_layout_cliente(guild_id: int, cfg: dict) -> ui.LayoutView:
    titulo = cfg.get("painel_titulo") or "🎫 Central de Suporte"
    desc = cfg.get("painel_desc") or "Precisa de ajuda? Selecione uma opção abaixo para abrir um ticket."
    cor = parse_cor(cfg.get("painel_cor") or "#1E6BFF")

    layout = ui.LayoutView(timeout=None)
    container = ui.Container(accent_color=cor)
    container.add_item(ui.TextDisplay(f"## {titulo}\n{desc}"))
    container.add_item(ui.Separator(divider=True))
    container.add_item(ui.ActionRow(SelectCategoriaV2(guild_id)))
    layout.add_item(container)
    return layout


def montar_layout_ticket_aberto(
    cfg: dict,
    cliente: discord.Member,
    categoria_nome: str,
    channel_id: int,
    staff_id: int | None = None,
) -> ui.LayoutView:
    num_curto = abs(channel_id) % 1000
    num_resumo = formatar_numero_ticket(channel_id)
    cor = parse_cor(cfg.get("painel_cor") or "#1E6BFF")
    linha_atendente = f"\nAtendente: <@{staff_id}>" if staff_id else ""

    texto_principal = (
        f"# 🎫 Ticket #{num_curto}\n"
        f"Olá {cliente.mention}! Descreva seu problema detalhadamente.\n"
        f"E depois aguarde um dos membros da equipe de suporte lhe atender!\n\n"
        f"Abriu o ticket em um horário de pico ou madrugada? Pode ser que demore um pouco mais para você ser atendido!"
    )
    texto_resumo = (
        f"**Resumo do ticket**\n"
        f"Número: `{num_resumo}`\n"
        f"Categoria: `{categoria_nome.lower()}`\n"
        f"Cliente: {cliente.mention}{linha_atendente}"
    )

    layout = ui.LayoutView(timeout=None)
    container = ui.Container(accent_color=cor)
    container.add_item(ui.TextDisplay(texto_principal))
    container.add_item(ui.Separator(divider=True))
    container.add_item(ui.TextDisplay(texto_resumo))
    container.add_item(ui.Separator(divider=True))
    container.add_item(ui.ActionRow(SelectAcoesEquipeV2()))
    container.add_item(ui.ActionRow(SelectAcoesUsuarioV2()))
    container.add_item(
        ui.ActionRow(
            ui.Button(label="Fechar", style=discord.ButtonStyle.danger, emoji="🔒", custom_id="v2_fechar_ticket"),
            ui.Button(label="Assumir", style=discord.ButtonStyle.success, emoji="🙋‍♂️", custom_id="v2_assumir_ticket"),
            ui.Button(label="Sair", style=discord.ButtonStyle.secondary, emoji="🚪", custom_id="v2_sair_ticket"),
        )
    )
    layout.add_item(container)
    return layout


def montar_layout_central(guild: discord.Guild, cfg: dict) -> ui.LayoutView:
    cats = database.get_categorias(guild.id)
    staff_role = guild.get_role(cfg["staff_role_id"]) if cfg.get("staff_role_id") else None
    log_chan = guild.get_channel(cfg["log_channel_id"]) if cfg.get("log_channel_id") else None
    fin_chan = guild.get_channel(cfg["finance_log_id"]) if cfg.get("finance_log_id") else None
    cat_padrao = guild.get_channel(cfg["default_category_id"]) if cfg.get("default_category_id") else None
    taxa_org = float(cfg.get("taxa_fixa_org", 0.0) or 0.0)
    topicos_ativos = sum(1 for c in cats if c.get("topico_channel_id"))
    nome_painel = cfg.get("painel_titulo") or "Central de Suporte"

    resumo = (
        f"## 🎛️ Central de Controle • {nome_painel}\n"
        f"*Gerenciamento visual do sistema de atendimento (Components V2).*\n\n"
        f"• **Status:** ✅ Ativo\n"
        f"• **Cor:** `{nome_cor_atual(cfg.get('painel_cor'))}`\n"
        f"• **Categorias:** `{len(cats)}` ativas (`{topicos_ativos}` em Modo Tópico)\n"
        f"• **Staff:** {staff_role.mention if staff_role else '`Não configurado`'}\n"
        f"• **Logs:** {log_chan.mention if log_chan else '`Não configurado`'} • **Financeiro:** {fin_chan.mention if fin_chan else '`Mesmo dos logs`'}\n"
        f"• **Categoria Padrão:** `{cat_padrao.name if cat_padrao else 'Sem categoria'}`\n"
        f"• **Taxa Fixa Org:** `R$ {taxa_org:.2f}` / ticket assumido"
    )

    layout = ui.LayoutView(timeout=600)
    container = ui.Container(accent_color=parse_cor(cfg.get("painel_cor") or "#1E6BFF"))
    container.add_item(ui.TextDisplay(resumo))
    container.add_item(ui.Separator(divider=True))
    container.add_item(
        ui.ActionRow(
            ui.Button(label="Nome", style=discord.ButtonStyle.secondary, emoji="🏷️", custom_id="v2_cc_nome"),
            ui.Button(label="Aparência", style=discord.ButtonStyle.primary, emoji="🎨", custom_id="v2_cc_aparencia"),
            ui.Button(label="Tipos", style=discord.ButtonStyle.primary, emoji="📁", custom_id="v2_cc_tipos"),
        )
    )
    container.add_item(
        ui.ActionRow(
            ui.Button(label="Staff & Taxa", style=discord.ButtonStyle.primary, emoji="👤", custom_id="v2_cc_staff"),
            ui.Button(label="Logs", style=discord.ButtonStyle.primary, emoji="✉️", custom_id="v2_cc_logs"),
            ui.Button(label="Destinos", style=discord.ButtonStyle.primary, emoji="📂", custom_id="v2_cc_destinos"),
        )
    )
    container.add_item(
        ui.ActionRow(
            ui.Button(label="Estatísticas", style=discord.ButtonStyle.secondary, emoji="📊", custom_id="v2_cc_stats"),
            ui.Button(label="Enviar Painel", style=discord.ButtonStyle.success, emoji="🚀", custom_id="v2_cc_enviar"),
            ui.Button(label="Resetar", style=discord.ButtonStyle.danger, emoji="🗑️", custom_id="v2_cc_resetar"),
        )
    )
    layout.add_item(container)
    return layout


# --- Modais ---
class ModalNomePainel(ui.Modal, title="Nome / Título do Painel"):
    nome = ui.TextInput(label="Título exibido no topo do painel", max_length=100, required=True)

    def __init__(self, cfg: dict):
        super().__init__()
        self.nome.default = cfg.get("painel_titulo") or "🎫 Central de Suporte"

    async def on_submit(self, interaction: discord.Interaction):
        database.update_config(interaction.guild.id, painel_titulo=self.nome.value.strip())
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.edit_message(view=montar_layout_central(interaction.guild, cfg))


class ModalAparenciaV2(ui.Modal, title="Cor, Título e Descrição V2"):
    cor_input = ui.TextInput(
        label="Cor (azul, vermelho, verde, roxo ou #HEX)",
        max_length=25,
        required=True,
    )
    desc_input = ui.TextInput(
        label="Descrição do painel",
        style=discord.TextStyle.paragraph,
        max_length=1500,
        required=True,
    )

    def __init__(self, cfg: dict):
        super().__init__()
        self.cor_input.default = cfg.get("painel_cor") or "#1E6BFF"
        self.desc_input.default = cfg.get("painel_desc") or "Precisa de ajuda? Selecione uma opção abaixo para abrir um ticket."

    async def on_submit(self, interaction: discord.Interaction):
        cor_resolvida = parse_cor(self.cor_input.value)
        database.update_config(
            interaction.guild.id,
            painel_cor=str(cor_resolvida),
            painel_desc=self.desc_input.value.replace("\\n", "\n"),
        )
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.edit_message(view=montar_layout_central(interaction.guild, cfg))


class ModalTaxaFixaOrg(ui.Modal, title="Taxa Fixa da Org por Ticket"):
    valor_taxa = ui.TextInput(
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
            return await interaction.response.send_message("❌ Digite um valor válido maior ou igual a 0.", ephemeral=True)

        database.update_config(interaction.guild.id, taxa_fixa_org=round(taxa, 2))
        cfg = database.get_config(interaction.guild.id)
        await interaction.response.edit_message(view=montar_layout_central(interaction.guild, cfg))


class ModalAddTipo(ui.Modal, title="Adicionar Tipo de Ticket"):
    nome = ui.TextInput(label="Nome da opção (Ex: Suporte)", max_length=80, required=True)
    descricao = ui.TextInput(label="Descrição curta", max_length=100, required=False)
    emoji = ui.TextInput(label="Emoji (Ex: 💰, 🛠️, 🎫)", max_length=10, required=False)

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
        await interaction.response.send_message("✅ Tipo de ticket adicionado!", ephemeral=True)


class ModalRenomearTicket(ui.Modal, title="Renomear Ticket"):
    novo_nome = ui.TextInput(label="Novo nome", placeholder="ex: suporte-cliente", max_length=90, required=True)

    async def on_submit(self, interaction: discord.Interaction):
        nome_limpo = self.novo_nome.value.strip().lower().replace(" ", "-")
        try:
            await interaction.channel.edit(name=nome_limpo)
            await interaction.response.send_message(f"✅ Nome atualizado para `{nome_limpo}`.", ephemeral=True)
        except discord.Forbidden:
            await interaction.response.send_message("❌ Sem permissão para renomear aqui.", ephemeral=True)


class ModalAdicionarPessoaTicket(ui.Modal, title="Adicionar Pessoa ao Ticket"):
    user_id_input = ui.TextInput(label="ID do usuário", placeholder="Cole o ID numérico do membro", max_length=25, required=True)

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


class ModalVenda(ui.Modal, title="Registrar Lançamento Manual"):
    lucro_org_input = ui.TextInput(label="Valor da Org / Taxa (Ex: 5.00)", placeholder="5.00", required=True)
    observacao_input = ui.TextInput(label="Observação", max_length=120, required=False)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            valor_org = float(self.lucro_org_input.value.replace(",", "."))
            if valor_org < 0:
                raise ValueError()
        except ValueError:
            return await interaction.response.send_message("❌ Digite um valor válido.", ephemeral=True)

        conn = sqlite3.connect(database.DB_NAME)
        cursor = conn.cursor()
        cursor.execute("SELECT staff_id FROM tickets WHERE channel_id = ?", (interaction.channel.id,))
        res = cursor.fetchone()
        conn.close()

        staff_id = res[0] if (res and res[0]) else interaction.user.id
        database.registrar_venda(interaction.guild.id, staff_id, interaction.channel.id, 0.0, round(valor_org, 2), 0.0)

        msg_layout = ui.LayoutView(timeout=None)
        box = ui.Container(accent_color=discord.Color.green())
        obs_txt = f"\n**Observação:** {self.observacao_input.value.strip()}" if self.observacao_input.value.strip() else ""
        box.add_item(
            ui.TextDisplay(
                f"## 💰 Lançamento da Org Registrado!\n"
                f"**Atendente:** <@{staff_id}>\n"
                f"**Valor da Org:** `R$ {valor_org:.2f}`{obs_txt}"
            )
        )
        msg_layout.add_item(box)
        await interaction.response.send_message(view=msg_layout)


# --- Componentes Interativos V2 ---
async def gerar_arquivo_transcript(channel: discord.abc.Messageable) -> discord.File:
    mensagens = []
    async for msg in channel.history(limit=500, oldest_first=True):
        hora = msg.created_at.strftime("%d/%m/%Y %H:%M")
        mensagens.append(f"[{hora}] {msg.author.name}: {msg.content}")
    texto = "\n".join(mensagens) or "Sem mensagens."
    nome_arq = getattr(channel, "name", "ticket")
    return discord.File(io.BytesIO(texto.encode("utf-8")), filename=f"transcript-{nome_arq}.txt")


class SelectAcoesEquipeV2(ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(label="Transcript", value="transcript", description="Gerar histórico", emoji="📄"),
            discord.SelectOption(label="Adicionar pessoa", value="add_pessoa", description="Liberar acesso", emoji="➕"),
            discord.SelectOption(label="Renomear", value="renomear", description="Alterar nome", emoji="✏️"),
            discord.SelectOption(label="Respostas rápidas", value="respostas_rapidas", description="Mensagem padrão", emoji="📋"),
            discord.SelectOption(label="Lançamento manual", value="lancamento", description="Registrar taxa/valor da org", emoji="💰"),
        ]
        super().__init__(
            placeholder="Ações da equipe...",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="v2_acoes_equipe_ticket",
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
                "📋 **Respostas rápidas:**\n• *Envie os detalhes ou prints aqui.*\n• *Atendimento iniciado, como posso ajudar?*",
                ephemeral=True,
            )
        elif escolha == "lancamento":
            await interaction.response.send_modal(ModalVenda())


class SelectAcoesUsuarioV2(ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(label="Informações do ticket", value="info_ticket", description="Ver status e atendente", emoji="ℹ️"),
            discord.SelectOption(label="Atualizar painel", value="atualizar_painel", description="Recarregar layout", emoji="🔄"),
        ]
        super().__init__(
            placeholder="Ações do usuário...",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="v2_acoes_usuario_ticket",
        )

    async def callback(self, interaction: discord.Interaction):
        conn = sqlite3.connect(database.DB_NAME)
        cursor = conn.cursor()
        cursor.execute("SELECT user_id, staff_id, categoria, status FROM tickets WHERE channel_id = ?", (interaction.channel.id,))
        row = cursor.fetchone()
        conn.close()

        cliente_id = row[0] if row else interaction.user.id
        staff_id = row[1] if (row and row[1]) else None
        categoria_nome = row[2] if (row and row[2]) else "suporte"
        status_txt = row[3] if (row and row[3]) else "aberto"

        if self.values[0] == "info_ticket":
            await interaction.response.send_message(
                f"ℹ️ **Número:** `{formatar_numero_ticket(interaction.channel.id)}` | "
                f"**Categoria:** `{categoria_nome}` | **Status:** `{status_txt}` | "
                f"**Cliente:** <@{cliente_id}> | **Atendente:** {f'<@{staff_id}>' if staff_id else 'Aguardando'}",
                ephemeral=True,
            )
        else:
            cfg = database.get_config(interaction.guild.id)
            cliente = interaction.guild.get_member(cliente_id) or interaction.user
            await interaction.response.edit_message(
                view=montar_layout_ticket_aberto(cfg, cliente, categoria_nome, interaction.channel.id, staff_id)
            )


class SelectCategoriaV2(ui.Select):
    def __init__(self, guild_id: int | None):
        cats = database.get_categorias(guild_id) if guild_id is not None else []
        if not cats:
            options = [
                discord.SelectOption(label="Suporte Geral", value="geral", description="Abrir atendimento com a equipe", emoji="🎫")
            ]
        else:
            options = [
                discord.SelectOption(
                    label=c["nome"][:100],
                    value=str(c["id"]),
                    description=(c["descricao"] or "Abrir atendimento")[:100],
                    emoji=c["emoji"] if c.get("emoji") else "🎫",
                )
                for c in cats[:25]
            ]
        cid = f"v2_select_ticket_{guild_id}" if guild_id is not None else "v2_select_ticket_default"
        super().__init__(
            placeholder="Selecione a categoria do ticket...",
            min_values=1,
            max_values=1,
            options=options,
            custom_id=cid,
        )

    async def callback(self, interaction: discord.Interaction):
        guild = interaction.guild
        if not guild:
            return
        escolha = self.values[0]
        cfg = database.get_config(guild.id)

        cat_nome = "Suporte"
        discord_cat_id = cfg.get("default_category_id")
        cargo_especifico_id = None
        topico_channel_id = None

        if escolha != "geral":
            cats = database.get_categorias(guild.id)
            encontrada = next((c for c in cats if str(c["id"]) == escolha), None)
            if encontrada:
                cat_nome = encontrada["nome"]
                discord_cat_id = encontrada.get("discord_cat_id") or discord_cat_id
                cargo_especifico_id = encontrada.get("cargo_especifico_id")
                topico_channel_id = encontrada.get("topico_channel_id")

        staff_role = guild.get_role(cfg["staff_role_id"]) if cfg.get("staff_role_id") else None
        extra_role = guild.get_role(cargo_especifico_id) if cargo_especifico_id else None

        mencoes = []
        if extra_role:
            mencoes.append(extra_role.mention)
        elif staff_role:
            mencoes.append(staff_role.mention)

        if topico_channel_id:
            canal_base = guild.get_channel(topico_channel_id)
            if not isinstance(canal_base, discord.TextChannel):
                return await interaction.response.send_message("❌ Canal de tópicos inválido.", ephemeral=True)
            try:
                topico = await canal_base.create_thread(
                    name=f"ticket-{interaction.user.name}"[:95],
                    type=discord.ChannelType.private_thread,
                    invitable=False,
                )
            except discord.Forbidden:
                return await interaction.response.send_message("❌ Sem permissão para criar tópicos privados.", ephemeral=True)

            conn = sqlite3.connect(database.DB_NAME)
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO tickets (channel_id, guild_id, user_id, staff_id, categoria, status) VALUES (?, ?, ?, ?, ?, ?)",
                (topico.id, guild.id, interaction.user.id, None, cat_nome, "aberto"),
            )
            conn.commit()
            conn.close()

            layout_ticket = montar_layout_ticket_aberto(cfg, interaction.user, cat_nome, topico.id, None)
            if mencoes:
                await topico.send(" ".join(mencoes))
            await topico.send(view=layout_ticket)
            return await interaction.response.send_message(f"✅ Ticket aberto em tópico: {topico.mention}", ephemeral=True)

        category = guild.get_channel(discord_cat_id) if discord_cat_id else None
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(read_messages=False),
            interaction.user: discord.PermissionOverwrite(read_messages=True, send_messages=True, attach_files=True),
            guild.me: discord.PermissionOverwrite(read_messages=True, send_messages=True, manage_channels=True),
        }
        if staff_role:
            overwrites[staff_role] = discord.PermissionOverwrite(read_messages=True, send_messages=True)
        if extra_role:
            overwrites[extra_role] = discord.PermissionOverwrite(read_messages=True, send_messages=True)

        try:
            canal = await guild.create_text_channel(
                name=f"ticket-{interaction.user.name}"[:95],
                category=category,
                overwrites=overwrites,
            )
        except discord.Forbidden:
            return await interaction.response.send_message("❌ Sem permissão para criar canais. Ative **Gerenciar Canais**.", ephemeral=True)

        conn = sqlite3.connect(database.DB_NAME)
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO tickets (channel_id, guild_id, user_id, staff_id, categoria, status) VALUES (?, ?, ?, ?, ?, ?)",
            (canal.id, guild.id, interaction.user.id, None, cat_nome, "aberto"),
        )
        conn.commit()
        conn.close()

        layout_ticket = montar_layout_ticket_aberto(cfg, interaction.user, cat_nome, canal.id, None)
        if mencoes:
            await canal.send(" ".join(mencoes))
        await canal.send(view=layout_ticket)
        await interaction.response.send_message(f"✅ Ticket criado: {canal.mention}", ephemeral=True)


class BotTicketsV2(commands.Bot):
    def __init__(self):
        intents = discord.Intents.all()
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        database.init_db()
        self.add_view(montar_layout_ticket_aberto({}, discord.Object(id=1) if False else None, "suporte", 0, None) if False else ui.LayoutView(timeout=None))
        conn = sqlite3.connect(database.DB_NAME)
        cursor = conn.cursor()
        cursor.execute("SELECT guild_id FROM config")
        for (gid,) in cursor.fetchall():
            cfg = database.get_config(gid)
            self.add_view(montar_layout_cliente(gid, cfg))
        conn.close()
        await self.tree.sync()
        print("Sistema de Tickets V2 online!")

    async def on_interaction(self, interaction: discord.Interaction):
        if interaction.type == discord.InteractionType.component and interaction.data:
            cid = interaction.data.get("custom_id", "")
            guild = interaction.guild
            if not guild:
                return

            if cid == "v2_cc_nome":
                cfg = database.get_config(guild.id)
                return await interaction.response.send_modal(ModalNomePainel(cfg))
            if cid == "v2_cc_aparencia":
                cfg = database.get_config(guild.id)
                return await interaction.response.send_modal(ModalAparenciaV2(cfg))
            if cid == "v2_cc_tipos":
                return await interaction.response.send_modal(ModalAddTipo())
            if cid == "v2_cc_staff":
                cfg = database.get_config(guild.id)
                return await interaction.response.send_modal(ModalTaxaFixaOrg(cfg))
            if cid == "v2_cc_logs":
                return await interaction.response.send_message(
                    "✉️ Use `/config_logs` para definir os canais de logs gerais e financeiros.",
                    ephemeral=True,
                )
            if cid == "v2_cc_destinos":
                return await interaction.response.send_message(
                    "📂 Use `/config_categoria` para escolher a categoria padrão dos canais.",
                    ephemeral=True,
                )
            if cid == "v2_cc_stats":
                cfg = database.get_config(guild.id)
                taxa_atual = float(cfg.get("taxa_fixa_org", 0.0) or 0.0)
                rows = database.get_ranking(guild.id)
                if not rows:
                    txt = f"**Taxa Fixa Atual:** `R$ {taxa_atual:.2f}` por ticket\n\nNenhum ticket assumido e finalizado registrado até agora."
                else:
                    total_org = sum(float(r[3] or 0.0) for r in rows)
                    total_tickets = sum(int(r[1] or 0) for r in rows)
                    linhas = [f"**Taxa Fixa Atual:** `R$ {taxa_atual:.2f}` | **Tickets:** `{total_tickets}` | **Total Org:** **R$ {total_org:.2f}**\n"]
                    for idx, (staff_id, qtd, _, lucro_org, _) in enumerate(rows, start=1):
                        linhas.append(f"**{idx}.** <@{staff_id}> — `{qtd}` tickets | Org: **R$ {(lucro_org or 0.0):.2f}**")
                    txt = "\n".join(linhas)
                return await interaction.response.send_message(f"📊 **Taxa da Org & Ranking Staff**\n\n{txt}", ephemeral=True)
            if cid == "v2_cc_enviar":
                cfg = database.get_config(guild.id)
                layout = montar_layout_cliente(guild.id, cfg)
                self.add_view(layout)
                await interaction.channel.send(view=layout)
                return await interaction.response.send_message("✅ Painel V2 enviado neste canal!", ephemeral=True)
            if cid == "v2_cc_resetar":
                database.update_config(
                    guild.id,
                    painel_titulo="🎫 Central de Suporte",
                    painel_desc="Precisa de ajuda? Selecione uma opção abaixo para abrir um ticket.",
                    painel_cor="#1E6BFF",
                )
                cfg = database.get_config(guild.id)
                return await interaction.response.edit_message(view=montar_layout_central(guild, cfg))

            if cid == "v2_assumir_ticket":
                cfg = database.get_config(guild.id)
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
                cliente = guild.get_member(cliente_id) or interaction.user
                novo_layout = montar_layout_ticket_aberto(cfg, cliente, categoria_nome, interaction.channel.id, interaction.user.id)
                await interaction.message.edit(view=novo_layout)
                return await interaction.response.send_message(f"✅ {interaction.user.mention} assumiu este ticket!")

            if cid == "v2_sair_ticket":
                try:
                    if isinstance(interaction.channel, discord.Thread):
                        await interaction.channel.remove_user(interaction.user)
                    else:
                        await interaction.channel.set_permissions(interaction.user, read_messages=False, send_messages=False)
                    return await interaction.response.send_message("🚪 Você saiu deste ticket.", ephemeral=True)
                except discord.Forbidden:
                    return await interaction.response.send_message("❌ Sem permissão para remover você daqui.", ephemeral=True)

            if cid == "v2_fechar_ticket":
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
                cfg = database.get_config(guild.id)
                taxa_org = float(cfg.get("taxa_fixa_org", 0.0) or 0.0)
                valor_contabilizado = 0.0
                if staff_id and taxa_org > 0:
                    valor_contabilizado = database.registrar_taxa_ticket_finalizado(guild.id, staff_id, canal_id, taxa_org)

                if cfg.get("log_channel_id"):
                    log_ch = guild.get_channel(cfg["log_channel_id"])
                    if isinstance(log_ch, discord.TextChannel) and log_ch.id != canal_id:
                        try:
                            resumo_log = (
                                f"📑 **Ticket Encerrado e Apagado**\n"
                                f"**Canal/Tópico:** `{nome_canal}` | **Categoria:** `{categoria_txt}`\n"
                                f"**Cliente:** {f'<@{cliente_id}>' if cliente_id else 'Desconhecido'} | "
                                f"**Atendente:** {f'<@{staff_id}>' if staff_id else 'Não assumido'}\n"
                                f"**Taxa Fixa Org:** `R$ {valor_contabilizado:.2f}`"
                            )
                            if arquivo:
                                await log_ch.send(resumo_log, file=arquivo)
                            else:
                                await log_ch.send(resumo_log)
                        except Exception:
                            pass

                await asyncio.sleep(3)
                try:
                    await canal_alvo.delete()
                except Exception:
                    pass

        await super().on_interaction(interaction)


bot = BotTicketsV2()


@bot.tree.command(name="painel", description="Abre a Central de Controle V2 para configurar ou enviar o painel")
@app_commands.checks.has_permissions(administrator=True)
async def painel(interaction: discord.Interaction):
    cfg = database.get_config(interaction.guild.id)
    await interaction.response.send_message(view=montar_layout_central(interaction.guild, cfg), ephemeral=True)


@bot.tree.command(name="config_logs", description="Define canais de logs gerais e financeiros")
@app_commands.checks.has_permissions(administrator=True)
async def config_logs(
    interaction: discord.Interaction,
    logs_gerais: discord.TextChannel,
    logs_financeiro: discord.TextChannel | None = None,
):
    database.update_config(
        interaction.guild.id,
        log_channel_id=logs_gerais.id,
        finance_log_id=logs_financeiro.id if logs_financeiro else None,
    )
    await interaction.response.send_message(
        f"✅ Logs configurados: geral em {logs_gerais.mention}"
        + (f" e financeiro em {logs_financeiro.mention}." else "."),
        ephemeral=True,
    )


@bot.tree.command(name="config_categoria", description="Define categoria padrão para canais de ticket")
@app_commands.checks.has_permissions(administrator=True)
async def config_categoria(interaction: discord.Interaction, categoria: discord.CategoryChannel):
    database.update_config(interaction.guild.id, default_category_id=categoria.id)
    await interaction.response.send_message(f"✅ Categoria padrão definida para **{categoria.name}**.", ephemeral=True)


if __name__ == "__main__":
    if not TOKEN:
        raise ValueError("Erro: A variável de ambiente TOKEN (ou DISCORD_TOKEN) não foi configurada!")

    threading.Thread(target=iniciar_flask, daemon=True).start()
    bot.run(TOKEN)
