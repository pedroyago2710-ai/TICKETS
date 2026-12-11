import os
import threading
from flask import Flask
import discord
from discord import app_commands, ui
from database import Database


# --- Servidor Flask em background para UptimeRobot ---
web_app = Flask(__name__)


@web_app.route("/")
def home() -> tuple[str, int]:
    return "Eagle Ticket Bot V2 online!", 200


def run_flask() -> None:
    port = int(os.getenv("PORT", "8080"))
    web_app.run(host="0.0.0.0", port=port, use_reloader=False)


# --- Helpers ---
def parse_color(hex_str: str | None) -> discord.Color:
    if not hex_str:
        return discord.Color.from_str("#1E6BFF")
    try:
        cleaned = hex_str.strip()
        if not cleaned.startswith("#"):
            cleaned = f"#{cleaned}"
        return discord.Color.from_str(cleaned)
    except ValueError:
        return discord.Color.from_str("#1E6BFF")


def parse_emoji_arg(emoji_str: str | None) -> str | discord.PartialEmoji | None:
    if not emoji_str:
        return "🎫"
    raw = emoji_str.strip()
    if raw.startswith("<") and raw.endswith(">"):
        animated = raw.startswith("<a:")
        inner = raw[3:-1] if animated else raw[2:-1]
        parts = inner.split(":")
        if len(parts) == 2 and parts[1].isdigit():
            return discord.PartialEmoji(name=parts[0], id=int(parts[1]), animated=animated)
    return raw


# --- Modais ---
class AppearanceModal(ui.Modal, title="Configurar Aparência do Painel"):
    panel_title = ui.TextInput(
        label="Título do Painel",
        placeholder="Ex: EAGLE ATENDIMENTO",
        max_length=100,
        required=True,
    )
    accent_color = ui.TextInput(
        label="Cor da Borda (HEX)",
        placeholder="Ex: #1E6BFF",
        max_length=16,
        required=True,
    )
    banner_url = ui.TextInput(
        label="URL do Banner (opcional)",
        placeholder="https://...",
        max_length=300,
        required=False,
    )
    panel_description = ui.TextInput(
        label="Descrição do Painel",
        style=discord.TextStyle.paragraph,
        max_length=1500,
        required=True,
    )

    def __init__(self, db: Database, guild_id: int, current_cfg: dict):
        super().__init__()
        self.db = db
        self.guild_id = guild_id
        self.panel_title.default = current_cfg.get("panel_title", "EAGLE ATENDIMENTO")
        self.accent_color.default = current_cfg.get("accent_color", "#1E6BFF")
        self.banner_url.default = current_cfg.get("banner_url") or ""
        self.panel_description.default = current_cfg.get("panel_description", "")

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        color_obj = parse_color(self.accent_color.value)
        banner_clean = self.banner_url.value.strip() or None
        self.db.update_guild_config(
            self.guild_id,
            panel_title=self.panel_title.value.strip(),
            accent_color=str(color_obj),
            banner_url=banner_clean,
            panel_description=self.panel_description.value.strip(),
        )
        view = ControlCenterView(self.db, interaction.guild)
        await interaction.response.edit_message(view=view)


class FeeModal(ui.Modal, title="Taxa Fixa da Organização"):
    fee_input = ui.TextInput(
        label="Valor da Taxa Fixa (R$)",
        placeholder="Ex: 5.00",
        max_length=20,
        required=True,
    )

    def __init__(self, db: Database, guild_id: int, current_fee: float):
        super().__init__()
        self.db = db
        self.guild_id = guild_id
        self.fee_input.default = f"{current_fee:.2f}"

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        try:
            normalized = self.fee_input.value.replace(",", ".").strip()
            value = max(0.0, float(normalized))
        except ValueError:
            await interaction.response.send_message(
                "Valor inválido. Digite um número como `5.00` ou `10`.",
                ephemeral=True,
            )
            return

        self.db.update_guild_config(self.guild_id, fixed_fee=value)
        view = ControlCenterView(self.db, interaction.guild)
        await interaction.response.edit_message(view=view)


class AddCategoryModal(ui.Modal, title="Adicionar Categoria de Ticket"):
    cat_name = ui.TextInput(
        label="Nome da Categoria",
        placeholder="Ex: Suporte Geral / Wager",
        max_length=80,
        required=True,
    )
    cat_emoji = ui.TextInput(
        label="Emoji",
        placeholder="Ex: 🎫 ou <:nome:123456789>",
        max_length=80,
        required=False,
    )
    cat_desc = ui.TextInput(
        label="Descrição Curta",
        placeholder="Ex: Abra aqui para falar com a equipe",
        max_length=100,
        required=True,
    )

    def __init__(self, db: Database, guild_id: int):
        super().__init__()
        self.db = db
        self.guild_id = guild_id

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        self.db.add_category(
            guild_id=self.guild_id,
            name=self.cat_name.value,
            description=self.cat_desc.value,
            emoji=self.cat_emoji.value or "🎫",
        )
        view = ControlCenterView(self.db, interaction.guild)
        await interaction.response.edit_message(view=view)


# --- Componentes V2 ---
class TicketCategorySelect(ui.Select):
    def __init__(self, db: Database, guild_id: int | None, categories: list[dict] | None = None):
        self.db = db
        self.guild_id = guild_id
        options: list[discord.SelectOption] = []

        if categories:
            for cat in categories[:25]:
                parsed_emoji = parse_emoji_arg(cat.get("emoji"))
                options.append(
                    discord.SelectOption(
                        label=cat["name"][:100],
                        description=(cat.get("description") or "Abrir atendimento")[:100],
                        value=str(cat["id"]),
                        emoji=parsed_emoji,
                    )
                )

        if not options:
            options.append(
                discord.SelectOption(
                    label="Suporte",
                    description="Abrir atendimento com a equipe",
                    value="default_support",
                    emoji="🎫",
                )
            )

        super().__init__(
            placeholder="Selecione a categoria do ticket...",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="eagle_ticket_category_select",
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if not guild:
            return

        selected_val = self.values[0]
        categories = self.db.get_categories(guild.id, only_enabled=True)
        chosen = next((c for c in categories if str(c["id"]) == selected_val), None)
        category_label = chosen["name"] if chosen else "Suporte"

        cfg = self.db.ensure_guild(guild.id)
        staff_role = guild.get_role(cfg["staff_role_id"]) if cfg.get("staff_role_id") else None

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            interaction.user: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                attach_files=True,
                read_message_history=True,
            ),
            guild.me: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                manage_channels=True,
                manage_messages=True,
            ),
        }
        if staff_role:
            overwrites[staff_role] = discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
            )

        parent_category = None
        if cfg.get("base_id"):
            maybe_cat = guild.get_channel(int(cfg["base_id"]))
            if isinstance(maybe_cat, discord.CategoryChannel):
                parent_category = maybe_cat

        safe_name = f"ticket-{interaction.user.name}".lower()[:90]
        channel = await guild.create_text_channel(
            name=safe_name,
            category=parent_category,
            overwrites=overwrites,
            reason=f"Ticket aberto por {interaction.user}",
        )

        self.db.create_ticket(
            guild_id=guild.id,
            channel_id=channel.id,
            opener_id=interaction.user.id,
            category_name=category_label,
        )

        ticket_view = TicketInsideView(self.db, accent_color=parse_color(cfg.get("accent_color")))
        await channel.send(
            content=f"{interaction.user.mention}" + (f" {staff_role.mention}" if staff_role else ""),
            view=ticket_view,
        )
        await interaction.response.send_message(
            f"Ticket criado em {channel.mention}.",
            ephemeral=True,
        )


class TicketPanelLayoutView(ui.LayoutView):
    def __init__(self, db: Database, guild_id: int | None = None):
        super().__init__(timeout=None)
        cfg = db.ensure_guild(guild_id) if guild_id is not None else {}
        categories = db.get_categories(guild_id, only_enabled=True) if guild_id is not None else []

        container = ui.Container(accent_color=parse_color(cfg.get("accent_color")))
        container.add_item(ui.TextDisplay(f"## {cfg.get('panel_title', 'EAGLE ATENDIMENTO')}"))
        container.add_item(ui.Separator())
        container.add_item(
            ui.TextDisplay(
                cfg.get(
                    "panel_description",
                    "Precisa de ajuda? Abra um ticket e nossa equipe estará pronta para atender você!",
                )
            )
        )

        banner_url = cfg.get("banner_url")
        if banner_url:
            container.add_item(ui.Separator())
            container.add_item(ui.MediaGallery(ui.MediaGalleryItem(media=banner_url)))

        container.add_item(ui.Separator())
        container.add_item(ui.ActionRow(TicketCategorySelect(db, guild_id, categories)))
        self.add_item(container)


class StaffActionsSelect(ui.Select):
    def __init__(self, db: Database):
        self.db = db
        options = [
            discord.SelectOption(
                label="Transcript",
                value="transcript",
                description="Gerar histórico deste ticket",
                emoji="📄",
            ),
            discord.SelectOption(
                label="Adicionar pessoa",
                value="add_pessoa",
                description="Liberar acesso para outro membro",
                emoji="➕",
            ),
            discord.SelectOption(
                label="Renomear",
                value="renomear",
                description="Alterar nome do canal",
                emoji="✏️",
            ),
            discord.SelectOption(
                label="Respostas rápidas",
                value="respostas_rapidas",
                description="Enviar mensagem padrão",
                emoji="📋",
            ),
        ]
        super().__init__(
            placeholder="Ações da equipe...",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="eagle_staff_actions_select",
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        choice = self.values[0]
        await interaction.response.send_message(
            f"Ação selecionada: **{choice}**.",
            ephemeral=True,
        )


class TicketInsideView(ui.LayoutView):
    def __init__(self, db: Database, accent_color: discord.Color | None = None):
        super().__init__(timeout=None)
        self.db = db

        container = ui.Container(accent_color=accent_color or discord.Color.from_str("#1E6BFF"))
        container.add_item(ui.TextDisplay("### 🎫 Atendimento Iniciado"))
        container.add_item(ui.Separator())
        container.add_item(
            ui.TextDisplay(
                "Descreva o motivo do atendimento com clareza.\n"
                "Nossa equipe irá assumir o ticket em breve."
            )
        )
        container.add_item(ui.Separator())

        btn_claim = ui.Button(
            label="Assumir",
            style=discord.ButtonStyle.success,
            emoji="🙋",
            custom_id="eagle_ticket_claim",
        )
        btn_claim.callback = self.on_claim

        btn_close = ui.Button(
            label="Fechar",
            style=discord.ButtonStyle.danger,
            emoji="🔒",
            custom_id="eagle_ticket_close",
        )
        btn_close.callback = self.on_close

        container.add_item(ui.ActionRow(btn_claim, btn_close))
        container.add_item(ui.ActionRow(StaffActionsSelect(db)))
        self.add_item(container)

    async def on_claim(self, interaction: discord.Interaction) -> None:
        if not interaction.channel:
            return
        self.db.claim_ticket(interaction.channel.id, interaction.user.id)
        await interaction.response.send_message(
            f"Ticket assumido por {interaction.user.mention}.",
        )

    async def on_close(self, interaction: discord.Interaction) -> None:
        if not interaction.guild or not isinstance(interaction.channel, discord.TextChannel):
            return
        cfg = self.db.ensure_guild(interaction.guild.id)
        fee = float(cfg.get("fixed_fee", 0.0))
        closed_data = self.db.close_ticket(interaction.channel.id, fee)
        applied_fee = float(closed_data["fee_amount"]) if closed_data else 0.0

        if cfg.get("log_channel_id"):
            log_ch = interaction.guild.get_channel(int(cfg["log_channel_id"]))
            if isinstance(log_ch, discord.TextChannel):
                await log_ch.send(
                    f"🔒 Ticket `{interaction.channel.name}` fechado por {interaction.user.mention} "
                    f"| Taxa da Org: `R$ {applied_fee:.2f}`"
                )

        await interaction.response.send_message(
            f"Ticket fechado. Taxa registrada na org: `R$ {applied_fee:.2f}`. Encerrando canal...",
        )
        await interaction.channel.delete(reason=f"Ticket encerrado por {interaction.user}")


class StatsLayoutView(ui.LayoutView):
    def __init__(self, db: Database, guild: discord.Guild):
        super().__init__(timeout=None)
        self.db = db
        self.guild = guild

        cfg = db.ensure_guild(guild.id)
        stats = db.get_stats(guild.id)

        container = ui.Container(accent_color=parse_color(cfg.get("accent_color")))
        container.add_item(ui.TextDisplay("## 🔍 Stats Tickets"))
        container.add_item(ui.Separator())
        container.add_item(
            ui.TextDisplay(
                f"👥 **Total:** `{stats['total']}`\n"
                f"📂 **Abertos:** `{stats['abertos']}`\n"
                f"🔒 **Fechados:** `{stats['fechados']}`\n"
                f"📦 **Arquivados:** `{stats['arquivados']}`\n"
                f"⭐ **Avaliação média:** `{stats['avaliacao_media']}`\n"
                f"💰 **Lucro da Org:** `R$ {stats['lucro_org']:.2f}`"
            )
        )
        container.add_item(ui.Separator())

        btn_back = ui.Button(
            label="Voltar",
            style=discord.ButtonStyle.secondary,
            emoji="⬅️",
            custom_id="eagle_stats_back",
        )
        btn_back.callback = self.on_back
        container.add_item(ui.ActionRow(btn_back))
        self.add_item(container)

    async def on_back(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        view = ControlCenterView(self.db, interaction.guild)
        await interaction.response.edit_message(view=view)


class ControlCenterView(ui.LayoutView):
    def __init__(self, db: Database, guild: discord.Guild):
        super().__init__(timeout=None)
        self.db = db
        self.guild = guild

        cfg = db.ensure_guild(guild.id)
        categories = db.get_categories(guild.id, only_enabled=True)
        total_cats = len(db.get_categories(guild.id, only_enabled=False))

        container = ui.Container(accent_color=parse_color(cfg.get("accent_color")))
        container.add_item(ui.TextDisplay("## 🎛️ Central de Controle: Painel de Tickets"))
        container.add_item(ui.Separator())
        container.add_item(
            ui.TextDisplay(
                "**Estado do Ambiente:**\n"
                f"• **Painel:** `{cfg.get('panel_title', 'EAGLE ATENDIMENTO')}`\n"
                f"• **Categorias Habilitadas:** `{len(categories)}/{total_cats}` ativas\n"
                f"• **Taxa Fixa da Org:** `R$ {float(cfg.get('fixed_fee', 0.0)):.2f}`"
            )
        )
        container.add_item(ui.Separator())

        btn_appearance = ui.Button(
            label="Aparência",
            style=discord.ButtonStyle.primary,
            emoji="🎨",
            custom_id="eagle_cc_appearance",
        )
        btn_appearance.callback = self.on_appearance

        btn_add_cat = ui.Button(
            label="Add Categoria",
            style=discord.ButtonStyle.primary,
            emoji="📁",
            custom_id="eagle_cc_add_cat",
        )
        btn_add_cat.callback = self.on_add_cat

        btn_fee = ui.Button(
            label="Taxa Fixa",
            style=discord.ButtonStyle.secondary,
            emoji="💰",
            custom_id="eagle_cc_fee",
        )
        btn_fee.callback = self.on_fee

        container.add_item(ui.ActionRow(btn_appearance, btn_add_cat, btn_fee))

        btn_stats = ui.Button(
            label="Estatísticas",
            style=discord.ButtonStyle.secondary,
            emoji="📊",
            custom_id="eagle_cc_stats",
        )
        btn_stats.callback = self.on_stats

        btn_send = ui.Button(
            label="Enviar Painel",
            style=discord.ButtonStyle.success,
            emoji="🚀",
            custom_id="eagle_cc_send",
        )
        btn_send.callback = self.on_send

        container.add_item(ui.ActionRow(btn_stats, btn_send))
        self.add_item(container)

    async def on_appearance(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        cfg = self.db.ensure_guild(interaction.guild.id)
        await interaction.response.send_modal(AppearanceModal(self.db, interaction.guild.id, cfg))

    async def on_add_cat(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        await interaction.response.send_modal(AddCategoryModal(self.db, interaction.guild.id))

    async def on_fee(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        cfg = self.db.ensure_guild(interaction.guild.id)
        await interaction.response.send_modal(
            FeeModal(self.db, interaction.guild.id, float(cfg.get("fixed_fee", 0.0)))
        )

    async def on_stats(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        view = StatsLayoutView(self.db, interaction.guild)
        await interaction.response.edit_message(view=view)

    async def on_send(self, interaction: discord.Interaction) -> None:
        if not interaction.guild or not isinstance(interaction.channel, discord.TextChannel):
            await interaction.response.send_message(
                "Use este botão dentro de um canal de texto.",
                ephemeral=True,
            )
            return
        panel_view = TicketPanelLayoutView(self.db, interaction.guild.id)
        await interaction.channel.send(view=panel_view)
        await interaction.response.send_message("Painel enviado neste canal.", ephemeral=True)


# --- Cliente Discord ---
class EagleTicketBot(discord.Client):
    def __init__(self):
        intents = discord.Intents.default()
        intents.guilds = True
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)
        self.db = Database()

    async def setup_hook(self) -> None:
        self.add_view(TicketPanelLayoutView(self.db))
        self.add_view(TicketInsideView(self.db))

        @self.tree.command(name="painel", description="Abre a Central de Controle de Tickets")
        @app_commands.default_permissions(administrator=True)
        async def painel_cmd(interaction: discord.Interaction) -> None:
            if not interaction.guild:
                await interaction.response.send_message(
                    "Comando disponível apenas em servidores.",
                    ephemeral=True,
                )
                return
            view = ControlCenterView(self.db, interaction.guild)
            await interaction.response.send_message(view=view, ephemeral=True)

        await self.tree.sync()


def main() -> None:
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise RuntimeError("Defina a variável de ambiente DISCORD_TOKEN antes de iniciar o bot.")

    flask_thread = threading.Thread(target=run_flask, daemon=True)
    flask_thread.start()

    bot = EagleTicketBot()
    bot.run(token)


if __name__ == "__main__":
    main()
