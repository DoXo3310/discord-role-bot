import os
import sys
import json
import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

# Force UTF-8 encoding on Windows standard output to prevent UnicodeEncodeError
if sys.platform == "win32" and hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

load_dotenv()

TOKEN = os.getenv("DISCORD_BOT_TOKEN")
ROLE_NAME = os.getenv("ROLE_NAME", "Повстанец хаоса")
AUTO_ASSIGN = os.getenv("AUTO_ASSIGN_ON_JOIN", "True").lower() == "true"
REGISTERED_ROLES_FILE = "registered_roles.json"


# ─── Persistent role storage ──────────────────────────────────────────────────

def load_registered_roles() -> list:
    """Load list of role names that have buttons saved from previous sessions."""
    if os.path.exists(REGISTERED_ROLES_FILE):
        try:
            with open(REGISTERED_ROLES_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return []


def save_registered_role(role_name: str) -> None:
    """Add a role name to the persistent JSON file."""
    roles = load_registered_roles()
    if role_name not in roles:
        roles.append(role_name)
        with open(REGISTERED_ROLES_FILE, "w", encoding="utf-8") as f:
            json.dump(roles, f, ensure_ascii=False, indent=2)


# ─── Role toggle helper ───────────────────────────────────────────────────────

async def toggle_role_helper(interaction: discord.Interaction, role_name: str):
    """Defer immediately, then toggle the given role for the interacting user."""
    # Defer FIRST — Discord requires acknowledgement within 3 seconds.
    await interaction.response.defer(ephemeral=True)

    guild = interaction.guild
    if not guild:
        await interaction.followup.send("Этот метод работает только на сервере!", ephemeral=True)
        return

    role = discord.utils.get(guild.roles, name=role_name)
    created_new = False
    if not role:
        try:
            role = await guild.create_role(name=role_name, reason="Автоматическое создание роли ботом")
            created_new = True
        except discord.Forbidden:
            await interaction.followup.send(
                f"❌ Ошибка: Роль **{role_name}** не найдена, и у бота нет прав "
                f"(Управление ролями / Manage Roles) для её создания.",
                ephemeral=True
            )
            return

    member = guild.get_member(interaction.user.id) or await guild.fetch_member(interaction.user.id)

    if role in member.roles:
        try:
            await member.remove_roles(role)
            await interaction.followup.send(f"⚔️ С вас снята роль **{role_name}**!", ephemeral=True)
        except discord.Forbidden:
            await interaction.followup.send(
                f"❌ У бота нет прав для снятия роли '{role_name}'.\n"
                f"Убедитесь, что роль бота стоит **выше** роли '{role_name}' в настройках сервера.",
                ephemeral=True
            )
    else:
        try:
            await member.add_roles(role)
            msg = f"⚔️ Вам выдана роль **{role_name}**! Добро пожаловать!"
            if created_new:
                msg = f"🆕 Роль **{role_name}** была создана и " + msg
            await interaction.followup.send(msg, ephemeral=True)
        except discord.Forbidden:
            await interaction.followup.send(
                f"❌ У бота нет прав для выдачи роли '{role_name}'.\n"
                f"Убедитесь, что роль бота стоит **выше** роли '{role_name}' в настройках сервера.",
                ephemeral=True
            )


# ─── Persistent view / button classes ────────────────────────────────────────

class RoleButton(discord.ui.Button):
    """A persistent button that toggles a specific role.
    The role name is encoded in the custom_id so it survives bot restarts."""

    def __init__(self, role_name: str):
        super().__init__(
            label=f"Получить / Убрать роль '{role_name}'",
            style=discord.ButtonStyle.danger,
            custom_id=f"toggle_role:{role_name}",
            emoji="⚔️"
        )

    async def callback(self, interaction: discord.Interaction):
        role_name = self.custom_id.split("toggle_role:", 1)[1]
        await toggle_role_helper(interaction, role_name)


class RoleView(discord.ui.View):
    """Persistent view wrapping a single RoleButton."""

    def __init__(self, role_name: str):
        super().__init__(timeout=None)
        self.add_item(RoleButton(role_name))


# ─── Bot class ────────────────────────────────────────────────────────────────

class ChaosBot(commands.Bot):
    def __init__(self, require_members_intent: bool = True):
        intents = discord.Intents.default()
        intents.members = require_members_intent
        intents.message_content = False
        super().__init__(command_prefix="!", intents=intents)
        self.require_members_intent = require_members_intent

    async def setup_hook(self):
        # Re-register persistent views for all role buttons created in previous sessions.
        # This ensures button clicks still work after a bot restart.
        registered = load_registered_roles()
        if ROLE_NAME not in registered:
            registered = [ROLE_NAME] + registered  # always include the default role

        for role_name in registered:
            self.add_view(RoleView(role_name))
            print(f"[Persistent] Зарегистрирован persistent view для роли '{role_name}'")

        # Sync slash commands with Discord
        print("Синхронизация команд...")
        dev_guild_id = os.getenv("DEV_GUILD_ID")
        if dev_guild_id:
            guild = discord.Object(id=int(dev_guild_id))
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
            print(f"Команды синхронизированы с dev-гильдией {dev_guild_id} (мгновенно)!")
        else:
            await self.tree.sync()
            print("Команды успешно синхронизированы!")

    async def on_ready(self):
        print("==================================================")
        print(f"Бот '{self.user.name}' успешно запущен и готов к работе!")
        print(f"Идентификатор бота (ID): {self.user.id}")
        print(f"Управление ролью: '{ROLE_NAME}'")
        if self.require_members_intent:
            print(f"Автовыдача при входе: {'Включена' if AUTO_ASSIGN else 'Выключена'}")
        else:
            print("Автовыдача при входе: Отключена (нет Server Members Intent)")
        print("==================================================")

    async def on_member_join(self, member: discord.Member):
        if AUTO_ASSIGN and self.require_members_intent:
            guild = member.guild
            role = discord.utils.get(guild.roles, name=ROLE_NAME)
            if not role:
                try:
                    role = await guild.create_role(
                        name=ROLE_NAME,
                        reason="Автоматическое создание роли при входе участника"
                    )
                    print(f"[Автовыдача] Роль '{ROLE_NAME}' не существовала — создана.")
                except discord.Forbidden:
                    print(f"[Автовыдача] Ошибка: нет прав для создания роли '{ROLE_NAME}'.")
                    return
            try:
                await member.add_roles(role)
                print(f"[Автовыдача] Роль '{ROLE_NAME}' выдана {member.name} (ID: {member.id})")
            except discord.Forbidden:
                print(f"[Автовыдача] Ошибка: нет прав для выдачи роли '{ROLE_NAME}' → {member.name}")


# ─── Bot startup & slash commands ────────────────────────────────────────────

def run_bot(token: str, require_members: bool):
    bot = ChaosBot(require_members_intent=require_members)

    # ── Global error handler ──────────────────────────────────────────────────
    @bot.tree.error
    async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
        print(f"[ERROR] Команда {interaction.command.name if interaction.command else '?'}: {error}")
        try:
            if not interaction.response.is_done():
                await interaction.response.send_message(f"❌ Ошибка: {error}", ephemeral=True)
            else:
                await interaction.followup.send(f"❌ Ошибка: {error}", ephemeral=True)
        except Exception as e:
            print(f"[ERROR] Не удалось отправить сообщение об ошибке: {e}")

    # ── /setup_button ─────────────────────────────────────────────────────────
    @bot.tree.command(
        name="setup_button",
        description="Отправить сообщение с кнопкой для получения роли"
    )
    @app_commands.default_permissions(manage_roles=True)
    async def setup_button(interaction: discord.Interaction, role_name: str = ROLE_NAME):
        print(f"[CMD] /setup_button от {interaction.user} для роли '{role_name}'")
        await interaction.response.defer(ephemeral=True)

        if not interaction.guild:
            await interaction.followup.send("Эта команда работает только на сервере!", ephemeral=True)
            return

        # Save role name so the button survives bot restarts
        save_registered_role(role_name)
        bot.add_view(RoleView(role_name))  # register for current session too

        embed = discord.Embed(
            title=f"⚔️ Роль: {role_name} ⚔️",
            description=f"Нажми на кнопку ниже, чтобы получить или убрать роль **{role_name}**.",
            color=discord.Color.dark_red()
        )
        if interaction.channel is None:
            await interaction.followup.send("Не удалось определить канал!", ephemeral=True)
            return
        await interaction.channel.send(embed=embed, view=RoleView(role_name))
        await interaction.followup.send("✅ Кнопка успешно создана в этом канале!", ephemeral=True)

    # ── /give_chaos ───────────────────────────────────────────────────────────
    @bot.tree.command(
        name="give_chaos",
        description="Вручную выдать роль 'Повстанец хаоса' выбранному пользователю"
    )
    @app_commands.default_permissions(manage_roles=True)
    async def give_chaos(interaction: discord.Interaction, member: discord.Member):
        await interaction.response.defer(ephemeral=True)

        guild = interaction.guild
        if not guild:
            await interaction.followup.send("Команда доступна только на сервере!", ephemeral=True)
            return

        role = discord.utils.get(guild.roles, name=ROLE_NAME)
        if not role:
            try:
                role = await guild.create_role(name=ROLE_NAME, reason="Автоматическое создание роли ботом")
            except discord.Forbidden:
                await interaction.followup.send(
                    f"❌ Роль **{ROLE_NAME}** не найдена, и у бота нет прав (Manage Roles) для её создания.",
                    ephemeral=True
                )
                return

        try:
            await member.add_roles(role)
            await interaction.followup.send(
                f"⚔️ Роль **{ROLE_NAME}** выдана пользователю {member.mention}!",
                ephemeral=True
            )
        except discord.Forbidden:
            await interaction.followup.send(
                "❌ Недостаточно прав для выдачи роли. Роль бота должна быть выше целевой роли.",
                ephemeral=True
            )

    # ── /give_role ────────────────────────────────────────────────────────────
    @bot.tree.command(
        name="give_role",
        description="Вручную выдать любую роль пользователю (создаёт роль, если её нет)"
    )
    @app_commands.default_permissions(manage_roles=True)
    async def give_role(interaction: discord.Interaction, member: discord.Member, role_name: str):
        await interaction.response.defer(ephemeral=True)

        guild = interaction.guild
        if not guild:
            await interaction.followup.send("Команда доступна только на сервере!", ephemeral=True)
            return

        role = discord.utils.get(guild.roles, name=role_name)
        created_new = False
        if not role:
            try:
                role = await guild.create_role(
                    name=role_name,
                    reason=f"Создание роли по команде от {interaction.user.name}"
                )
                created_new = True
            except discord.Forbidden:
                await interaction.followup.send(
                    f"❌ Роль **{role_name}** не найдена, и у бота нет прав (Manage Roles) для её создания.",
                    ephemeral=True
                )
                return

        try:
            await member.add_roles(role)
            prefix = f"🆕 Роль **{role_name}** была создана и " if created_new else ""
            await interaction.followup.send(
                f"{prefix}✅ Роль **{role_name}** выдана пользователю {member.mention}!",
                ephemeral=True
            )
        except discord.Forbidden:
            await interaction.followup.send(
                f"❌ Недостаточно прав для выдачи роли **{role_name}**. Роль бота должна быть выше.",
                ephemeral=True
            )

    bot.run(token)


# ─── Entry point ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    if not TOKEN or TOKEN == "YOUR_DISCORD_BOT_TOKEN_HERE":
        print("❌ Ошибка: Установите корректный DISCORD_BOT_TOKEN в файле .env!")
    else:
        try:
            run_bot(TOKEN, require_members=True)
        except discord.errors.PrivilegedIntentsRequired:
            print("\n⚠️ Предупреждение: Не удалось запустить бота с Server Members Intent.")
            print("Бот перезапускается без автовыдачи ролей на входе...")
            print("Slash-команды и кнопки остаются рабочими.")
            print("--------------------------------------------------")
            run_bot(TOKEN, require_members=False)
