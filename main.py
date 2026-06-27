import asyncio
import discord
from discord.ext import commands, tasks
from discord import app_commands
import datetime
import os
import pytz
from flask import Flask
import threading
import json
import logging
import re
import math
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

intents = discord.Intents.default()
intents.message_content = True
intents.guilds = True
intents.members = True
intents.messages = True

bot = commands.Bot(command_prefix="!", intents=intents)

FR_TIMEZONE = pytz.timezone("Europe/Paris")
BOT_DATA_FILE = "bot_data.json"

# Version de l'interface — incrémenter force la mise à jour du message persistant
INTERFACE_VERSION = "v4"

# Préfixe des rôles équipe dans Discord
TEAM_PREFIX = ">>"

# Durée d'une session en minutes
SESSION_DURATION_MINUTES = 39

LEVEL_EMOJIS = {
    "Débutant": "🟢",
    "Intermédiaire": "🟡",
    "Confirmé": "🔴",
}

# Couleurs Google Calendar (colorId → valeur RGB)
GOOGLE_CALENDAR_COLORS = {
    1:  (0x79, 0x86, 0xCB),  # Lavande
    2:  (0x33, 0xB6, 0x79),  # Sauge
    3:  (0x8E, 0x24, 0xAA),  # Raisin
    4:  (0xE6, 0x7C, 0x73),  # Flamant
    5:  (0xF6, 0xBF, 0x26),  # Banane
    6:  (0xF4, 0x51, 0x1E),  # Mandarine
    7:  (0x03, 0x9B, 0xE5),  # Paon
    8:  (0x61, 0x61, 0x61),  # Graphite
    9:  (0x3F, 0x51, 0xB5),  # Myrtille
    10: (0x0B, 0x80, 0x43),  # Basilic
    11: (0xD5, 0x00, 0x00),  # Tomate
}

# ---------------------------------------------------------------------------
# Persistance JSON
# ---------------------------------------------------------------------------

def load_bot_data():
    try:
        with open(BOT_DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"persistent_message_id": None, "external_message_id": None, "sessions": {}, "proposals": {}}


def save_bot_data(data):
    with open(BOT_DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


bot_data = load_bot_data()
for key in ("sessions", "proposals"):
    if key not in bot_data:
        bot_data[key] = {}

# ---------------------------------------------------------------------------
# Variables d'environnement
# ---------------------------------------------------------------------------

def get_env_variable(name):
    value = os.getenv(name)
    if value is None:
        raise ValueError(f"❌ Variable d'environnement '{name}' manquante.")
    return value


TOKEN             = get_env_variable("DISCORD_BOT_TOKEN")
FORUM_CHANNEL_ID  = int(get_env_variable("FORUM_CHANNEL_ID"))
ACTIONS_CHANNEL_ID = int(get_env_variable("ACTIONS_CHANNEL_ID"))

GENERAL_CHANNEL_ID  = os.getenv("GENERAL_CHANNEL_ID")
if GENERAL_CHANNEL_ID:
    GENERAL_CHANNEL_ID = int(GENERAL_CHANNEL_ID)

EXTERNAL_CHANNEL_ID = os.getenv("EXTERNAL_CHANNEL_ID")
if EXTERNAL_CHANNEL_ID:
    EXTERNAL_CHANNEL_ID = int(EXTERNAL_CHANNEL_ID)

GOOGLE_CALENDAR_ID   = os.getenv("GOOGLE_CALENDAR_ID")
GOOGLE_CREDENTIALS_JSON = os.getenv("GOOGLE_CREDENTIALS_JSON")


# ---------------------------------------------------------------------------
# Google Calendar — Service Account
# ---------------------------------------------------------------------------

def get_calendar_service():
    if not GOOGLE_CREDENTIALS_JSON or not GOOGLE_CALENDAR_ID:
        return None
    try:
        creds_dict = json.loads(GOOGLE_CREDENTIALS_JSON)
        credentials = service_account.Credentials.from_service_account_info(
            creds_dict, scopes=["https://www.googleapis.com/auth/calendar"]
        )
        return build("calendar", "v3", credentials=credentials)
    except Exception as e:
        logger.error(f"Erreur service Google Calendar : {e}")
        return None


def discord_color_to_gcal_color_id(discord_color_int: int) -> int:
    """Mappe une couleur Discord (entier RGB) vers le colorId Google Calendar le plus proche."""
    if not discord_color_int:
        return 9  # Myrtille par défaut
    r = (discord_color_int >> 16) & 0xFF
    g = (discord_color_int >> 8)  & 0xFF
    b =  discord_color_int        & 0xFF
    best_id, best_dist = 9, float("inf")
    for cid, (cr, cg, cb) in GOOGLE_CALENDAR_COLORS.items():
        dist = math.sqrt((r - cr)**2 + (g - cg)**2 + (b - cb)**2)
        if dist < best_dist:
            best_id, best_dist = cid, dist
    return best_id


def create_calendar_event(thread_id, title, equipe, arena, date_str,
                          times_list, organisateur, color_id=None, status_note=""):
    """Crée un événement Google Calendar. Retourne l'event_id ou None."""
    service = get_calendar_service()
    if not service:
        return None
    try:
        date_obj = datetime.datetime.strptime(date_str, "%d/%m/%Y").date()
        time_obj = datetime.datetime.strptime(times_list[0], "%H:%M").time()
        start_dt = FR_TIMEZONE.localize(datetime.datetime.combine(date_obj, time_obj))
        end_dt   = start_dt + datetime.timedelta(minutes=SESSION_DURATION_MINUTES)

        times_display = " ou ".join(times_list)
        note_line = f"\n⚠️ Statut : {status_note}\n" if status_note else ""
        description = (
            f"{note_line}"
            f"Session Discord — {equipe}\n"
            f"Arène : {arena}\n"
            f"Créneaux : {times_display}\n"
            f"Organisateur/Proposant : {organisateur}\n\n"
            f"discord_thread_id:{thread_id}"
        )

        event_body = {
            "summary":     title,
            "location":    f"Arène {arena}" if arena else "",
            "description": description,
            "start": {"dateTime": start_dt.isoformat(), "timeZone": "Europe/Paris"},
            "end":   {"dateTime": end_dt.isoformat(),   "timeZone": "Europe/Paris"},
        }
        if color_id:
            event_body["colorId"] = str(color_id)

        created = service.events().insert(calendarId=GOOGLE_CALENDAR_ID, body=event_body).execute()
        logger.info(f"Événement créé : {created.get('id')}")
        return created.get("id")
    except HttpError as e:
        logger.error(f"Erreur API Google Calendar : {e}")
        return None
    except Exception as e:
        logger.error(f"Erreur création événement : {e}")
        return None


def delete_calendar_event(event_id):
    service = get_calendar_service()
    if not service or not event_id:
        return False
    try:
        service.events().delete(calendarId=GOOGLE_CALENDAR_ID, eventId=event_id).execute()
        logger.info(f"Événement supprimé : {event_id}")
        return True
    except HttpError as e:
        logger.error(f"Erreur suppression Google Calendar : {e}")
        return False


def update_calendar_event(event_id, new_title: str = None, new_status_note: str = None):
    """Met à jour le titre et/ou le statut d'un événement Google Calendar existant."""
    service = get_calendar_service()
    if not service or not event_id:
        return False
    try:
        event = service.events().get(calendarId=GOOGLE_CALENDAR_ID, eventId=event_id).execute()
        if new_title:
            event["summary"] = new_title
        if new_status_note is not None:
            desc = event.get("description", "")
            # Remplacer la ligne ⚠️ Statut ou l'ajouter en tête
            desc = re.sub(r"⚠️ Statut :.*\n?", "", desc).strip()
            if new_status_note:
                desc = f"⚠️ Statut : {new_status_note}\n\n" + desc
            event["description"] = desc
        service.events().update(
            calendarId=GOOGLE_CALENDAR_ID, eventId=event_id, body=event
        ).execute()
        logger.info(f"Événement mis à jour : {event_id}")
        return True
    except HttpError as e:
        logger.error(f"Erreur mise à jour Google Calendar : {e}")
        return False


def get_future_calendar_events():
    service = get_calendar_service()
    if not service:
        return []
    try:
        now = datetime.datetime.utcnow().isoformat() + "Z"
        result = service.events().list(
            calendarId=GOOGLE_CALENDAR_ID,
            timeMin=now, maxResults=100,
            singleEvents=True, orderBy="startTime",
        ).execute()
        return result.get("items", [])
    except Exception as e:
        logger.error(f"Erreur récupération événements : {e}")
        return []

# ---------------------------------------------------------------------------
# Utilitaires Discord
# ---------------------------------------------------------------------------

def find_team_role(guild, team_name: str):
    """Trouve le rôle Discord d'une équipe (préfixé >>) par son nom."""
    if not guild or not team_name:
        return None
    search = team_name.strip().lower()
    for role in guild.roles:
        if role.name.startswith(TEAM_PREFIX):
            name = role.name[len(TEAM_PREFIX):].strip().lower()
            if name == search:
                return role
    return None





def get_user_team(member):
    if not member or not hasattr(member, "roles"):
        return "ASTT"
    for role in member.roles:
        if role.name.startswith(TEAM_PREFIX):
            name = role.name[len(TEAM_PREFIX):].strip()
            return name if name else "ASTT"
    return "ASTT"


def get_user_level(member):
    if not member or not hasattr(member, "roles"):
        return None
    names = [r.name.lower() for r in member.roles if not r.is_default()]
    if any("confirmé" in n or "pro" in n for n in names):
        return "Confirmé"
    if any("intermédiaire" in n or "intermediaire" in n for n in names):
        return "Intermédiaire"
    if any("débutant" in n or "debutant" in n for n in names):
        return "Débutant"
    return None


def build_thread_title(equipe, arena, date_str, times_list):
    times_display = " ou ".join(times_list)
    return f"» {equipe} - {arena} - {date_str} à {times_display}"


async def check_eva_availability(date_str, location_id=36):
    try:
        d = datetime.datetime.strptime(date_str, "%d/%m/%Y")
        return f"https://app.eva.gg/fr-FR/booking?locationId={location_id}&gameId=1&currentDate={d.strftime('%Y-%m-%d')}"
    except Exception:
        return f"https://app.eva.gg/fr-FR/booking?locationId={location_id}&gameId=1"

# ---------------------------------------------------------------------------
# Utilitaires — conflits de créneaux
# ---------------------------------------------------------------------------

def get_session_intervals(session: dict):
    """Retourne la liste des intervalles (start, end) pour une session."""
    intervals = []
    date_str = session.get("date", "")
    times = session.get("times", [])
    for t_str in times:
        try:
            date_obj = datetime.datetime.strptime(date_str, "%d/%m/%Y").date()
            time_obj = datetime.datetime.strptime(t_str, "%H:%M").time()
            start = FR_TIMEZONE.localize(datetime.datetime.combine(date_obj, time_obj))
            end   = start + datetime.timedelta(minutes=SESSION_DURATION_MINUTES)
            intervals.append((start, end))
        except Exception:
            pass
    return intervals


def count_overlapping_confirmed(date_str: str, time_str: str) -> int:
    """Compte le nombre de créneaux de sessions CONFIRMÉES qui se chevauchent avec le créneau donné.
    Les propositions en attente ne sont PAS comptabilisées."""
    try:
        date_obj  = datetime.datetime.strptime(date_str, "%d/%m/%Y").date()
        time_obj  = datetime.datetime.strptime(time_str, "%H:%M").time()
        new_start = FR_TIMEZONE.localize(datetime.datetime.combine(date_obj, time_obj))
        new_end   = new_start + datetime.timedelta(minutes=SESSION_DURATION_MINUTES)
    except Exception:
        return 0

    count = 0
    for session in bot_data.get("sessions", {}).values():
        for start, end in get_session_intervals(session):
            if new_start < end and new_end > start:
                count += 1
    return count


# ---------------------------------------------------------------------------
# Utilitaires — suppression automatique des messages
# ---------------------------------------------------------------------------

async def auto_delete_after(msg: discord.Message, delay: int = 10):
    """Supprime un message dans `delay` secondes (best-effort)."""
    await asyncio.sleep(delay)
    try:
        await msg.delete()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# MODAL — Créer une session  (5 champs Discord max)
# ---------------------------------------------------------------------------

class CreatePartyModal(discord.ui.Modal, title="🎮 Créer une session de jeu"):
    def __init__(self, bot_ref, user_level=None, user_team="ASTT"):
        super().__init__()
        self.bot_ref = bot_ref
        default_level = user_level or "Débutant"

        self.equipe = discord.ui.TextInput(
            label="Équipe (vide = ASTT)", placeholder="ASTT",
            default=user_team, required=False, max_length=30,
        )
        self.level = discord.ui.TextInput(
            label="Niveau (Débutant / Intermédiaire / Confirmé)",
            placeholder=default_level, default=default_level,
            required=True, max_length=30,
        )
        self.arena = discord.ui.TextInput(
            label="Arène (nom ou numéro)", placeholder="Arène 1",
            required=True, max_length=30,
        )
        self.date = discord.ui.TextInput(
            label="Date (JJ/MM/AAAA)",
            placeholder=datetime.datetime.now(FR_TIMEZONE).strftime("%d/%m/%Y"),
            required=True,
        )
        self.times = discord.ui.TextInput(
            label="Créneau(x)  ex: 20:30  ou  20:30,22:00",
            placeholder="20:30", required=True, max_length=15,
        )
        for item in (self.equipe, self.level, self.arena, self.date, self.times):
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            equipe    = self.equipe.value.strip() or "ASTT"
            level     = self.level.value.strip().capitalize()
            emoji     = LEVEL_EMOJIS.get(level, "❓")
            arena     = self.arena.value.strip()
            date_str  = self.date.value.strip()
            times_raw = self.times.value.strip()

            try:
                date_obj = datetime.datetime.strptime(date_str, "%d/%m/%Y").date()
            except ValueError:
                await interaction.response.send_message("❌ Format de date invalide. Utilise JJ/MM/AAAA.", ephemeral=True)
                return

            now_tz     = datetime.datetime.now(FR_TIMEZONE)
            times_list = []
            for ts in [t.strip() for t in re.split(r"[,;/ ]+", times_raw) if t.strip()][:2]:
                try:
                    t_obj = datetime.datetime.strptime(ts, "%H:%M").time()
                except ValueError:
                    await interaction.response.send_message(f"❌ Heure invalide : **{ts}**. Utilise HH:MM.", ephemeral=True)
                    return
                if FR_TIMEZONE.localize(datetime.datetime.combine(date_obj, t_obj)) <= now_tz:
                    await interaction.response.send_message(f"❌ Le créneau **{ts}** est dans le passé.", ephemeral=True)
                    return
                times_list.append(ts)

            if not times_list:
                await interaction.response.send_message("❌ Indique au moins un créneau.", ephemeral=True)
                return

            # Vérifier les conflits (max 2 sessions confirmées simultanées)
            for ts in times_list:
                conflicts = count_overlapping_confirmed(date_str, ts)
                if conflicts >= 2:
                    try:
                        t_obj    = datetime.datetime.strptime(ts, "%H:%M").time()
                        end_dt   = FR_TIMEZONE.localize(datetime.datetime.combine(date_obj, t_obj)) + datetime.timedelta(minutes=SESSION_DURATION_MINUTES)
                        end_str  = end_dt.strftime("%H:%M")
                    except Exception:
                        end_str = "?"
                    await interaction.response.send_message(
                        f"❌ Le créneau **{ts}** est complet — les 2 arènes sont déjà réservées "
                        f"de **{ts}** à **{end_str}**.\nChoisis un autre horaire.",
                        ephemeral=True,
                    )
                    return

            # Forum matchmaking unique
            forum_channel = bot.get_channel(FORUM_CHANNEL_ID)
            if not isinstance(forum_channel, discord.ForumChannel):
                await interaction.response.send_message("❌ Canal forum introuvable.", ephemeral=True)
                return

            thread_title = build_thread_title(equipe, arena, date_str, times_list)
            if any(t.name == thread_title for t in forum_channel.threads):
                await interaction.response.send_message(f"❌ Session identique déjà existante : **{thread_title}**", ephemeral=True)
                return

            await interaction.response.send_message("✅ Session créée avec succès !", ephemeral=True)

            # Nettoyer DM
            try:
                dm = await interaction.user.create_dm()
                async for m in dm.history(limit=50):
                    if m.author == bot.user:
                        try: await m.delete()
                        except Exception: pass
            except Exception:
                pass

            eva_url = await check_eva_availability(date_str)
            msg  = f"# 🎮 Session de Jeu — {level} {emoji}\n\n"
            msg += f"## 📋 Informations\n"
            msg += f"**Équipe** : {equipe} | **Niveau** : {level} {emoji}\n"
            msg += f"**Arène** : {arena} | **Date** : {date_str}\n"
            msg += f"**Organisateur** : {interaction.user.mention}\n\n"
            if len(times_list) == 1:
                msg += f"**Heure** : {times_list[0]}\n"
            else:
                msg += "**Créneaux** :\n" + "".join(f"• Créneau {i+1} : {t}\n" for i, t in enumerate(times_list))
            msg += (
                f"\n## 🔗 Réservation EVA\n"
                f"[➤ Vérifiez et réservez sur EVA.gg]({eva_url})\n"
                f"*Pensez à réserver rapidement !*\n\n"
                f"## 💬 Comment participer ?\n"
                f"• ✅ **Je participe** — Confirmer\n"
                f"• ❌ **Je ne peux pas** — Signaler votre absence\n"
                f"• ❓ **Peut-être** — Vous hésitez\n\n"
                f"**Bonne session ! 🎯**"
            )

            thread_with_message = await forum_channel.create_thread(
                name=thread_title, content=msg, auto_archive_duration=4320,
            )
            new_thread     = thread_with_message.thread
            initial_message = thread_with_message.message

            try:
                await initial_message.add_reaction("✅")
                await initial_message.add_reaction("❌")
                await initial_message.add_reaction("❓")
                await initial_message.remove_reaction("❌", bot.user)
                await initial_message.remove_reaction("❓", bot.user)
            except discord.HTTPException:
                pass

            # Couleur Google Calendar = couleur du rôle équipe
            color_id = None
            if interaction.guild:
                team_role = find_team_role(interaction.guild, equipe)
                if team_role and team_role.color.value:
                    color_id = discord_color_to_gcal_color_id(team_role.color.value)

            cal_event_id = create_calendar_event(
                thread_id=str(new_thread.id), title=thread_title,
                equipe=equipe, arena=arena, date_str=date_str,
                times_list=times_list, organisateur=interaction.user.display_name,
                color_id=color_id,
            )

            bot_data["sessions"][str(new_thread.id)] = {
                "title": thread_title, "equipe": equipe, "arena": arena,
                "date": date_str, "times": times_list, "level": level,
                "google_event_id": cal_event_id,
            }
            save_bot_data(bot_data)

            # Annonce @everyone uniquement si ASTT
            if equipe.upper() == "ASTT" and GENERAL_CHANNEL_ID and interaction.guild:
                general_ch = bot.get_channel(GENERAL_CHANNEL_ID)
                if general_ch:
                    try:
                        thread_url    = f"https://discord.com/channels/{interaction.guild.id}/{new_thread.id}"
                        times_display = " ou ".join(times_list)
                        general_msg = await general_ch.send(
                            f"@everyone\n\n🎮 **Nouvelle session de jeu !**\n\n"
                            f"**Équipe** : {equipe} | **Niveau** : {level} {emoji}\n"
                            f"**Arène** : {arena} | **Date** : {date_str} à {times_display}\n"
                            f"**Organisateur** : {interaction.user.mention}\n\n"
                            f"[➤ Rejoindre la session]({thread_url})"
                        )
                        bot_data["sessions"][str(new_thread.id)]["general_message_id"] = str(general_msg.id)
                        save_bot_data(bot_data)
                    except discord.HTTPException as e:
                        logger.warning(f"Annonce générale impossible : {e}")


        except Exception as e:
            logger.error(f"Erreur création session : {e}")
            try:
                msg_err = "❌ Erreur lors de la création. Réessaye."
                if not interaction.response.is_done():
                    await interaction.response.send_message(msg_err, ephemeral=True)
                else:
                    await interaction.followup.send(msg_err, ephemeral=True)
            except Exception:
                pass

# ---------------------------------------------------------------------------
# Utilitaires — forums et canaux par équipe
# ---------------------------------------------------------------------------

def get_general_channel():
    """Retourne le canal général ASTT."""
    if GENERAL_CHANNEL_ID:
        return bot.get_channel(GENERAL_CHANNEL_ID)
    return None


def build_proposal_embed(p: dict, status: str = "pending", by: str = "") -> discord.Embed:
    """Construit l'embed complet d'une proposition de match pour le post de forum."""
    if status == "accepted":
        color, badge = discord.Color.green(), "✅ Confirmé"
    elif status == "refused":
        color, badge = discord.Color.red(), "❌ Refusé"
    else:
        color, badge = discord.Color.orange(), "⏳ En attente de validation"

    embed = discord.Embed(
        title=f"{badge} — {p['organisation']} vs ASTT",
        color=color,
    )
    embed.add_field(name="🏢 Organisation adverse", value=p["organisation"], inline=True)
    embed.add_field(name="📅 Date",                 value=p["date"],         inline=True)
    embed.add_field(name="⏰ Créneau(x)",           value=p.get("heure", "—"), inline=True)
    if p.get("note"):
        embed.add_field(name="💬 Message", value=p["note"], inline=False)
    gc_status = "📅 Enregistré Google Calendar" if p.get("google_event_id") else "⬜ Sans Google Calendar"
    footer = gc_status
    if by:
        action = "Accepté" if status == "accepted" else "Refusé"
        footer += f" • {action} par {by}"
    embed.set_footer(text=footer)
    return embed


# ---------------------------------------------------------------------------
# VUE — Post de forum : boutons Accepter / Refuser (persistante)
# ---------------------------------------------------------------------------

class ProposalForumView(discord.ui.View):
    """Vue persistante dans le post de forum d'une proposition. Boutons valables jusqu'à action."""
    def __init__(self, proposal_id: str):
        super().__init__(timeout=None)
        self._pid = proposal_id
        accept_btn = discord.ui.Button(
            label="✅ Accepter",
            style=discord.ButtonStyle.success,
            custom_id=f"prop_accept_{proposal_id}",
        )
        refuse_btn = discord.ui.Button(
            label="❌ Refuser",
            style=discord.ButtonStyle.danger,
            custom_id=f"prop_refuse_{proposal_id}",
        )
        accept_btn.callback = self._accept
        refuse_btn.callback = self._refuse
        self.add_item(accept_btn)
        self.add_item(refuse_btn)

    def _pid_from(self, custom_id: str) -> str:
        return custom_id.replace("prop_accept_", "").replace("prop_refuse_", "")

    async def _check_perm(self, interaction: discord.Interaction, equipe_cible: str) -> bool:
        is_admin = bool(interaction.guild and interaction.user.guild_permissions.manage_channels)
        if is_admin:
            return True
        user_team = get_user_team(interaction.user)
        if user_team == "ASTT":
            return True
        await interaction.response.send_message(
            "❌ Tu n'as pas les droits pour gérer cette proposition.", ephemeral=True
        )
        return False

    async def _accept(self, interaction: discord.Interaction):
        pid = self._pid_from(interaction.data["custom_id"])
        p   = bot_data.get("proposals", {}).get(pid)
        if not p:
            await interaction.response.send_message("❌ Proposition introuvable.", ephemeral=True)
            return
        if p.get("statut") == "confirmé":
            await interaction.response.send_message("ℹ️ Cette proposition a déjà été traitée.", ephemeral=True)
            return
        if not await self._check_perm(interaction, p["equipe_cible"]):
            return

        await interaction.response.defer()

        new_title = f"✅ Confirmé — {p['organisation']} vs ASTT"
        gc_ok = update_calendar_event(
            p.get("google_event_id"),
            new_title=new_title,
            new_status_note=f"CONFIRMÉ — accepté par {interaction.user.display_name}",
        )
        bot_data["proposals"][pid]["statut"]    = "confirmé"
        bot_data["proposals"][pid]["traité_par"] = interaction.user.display_name
        save_bot_data(bot_data)

        # Désactiver les boutons et mettre à jour l'embed dans le fil
        for child in self.children:
            child.disabled = True
        updated_embed = build_proposal_embed(p, status="accepted", by=interaction.user.display_name)
        try:
            await interaction.message.edit(embed=updated_embed, view=self)
        except Exception:
            pass

        # Renommer le fil de forum
        try:
            new_name = f"✅ Confirmé — {p['organisation']} vs ASTT — {p.get('date', '')}"
            await interaction.channel.edit(name=new_name[:100])
        except Exception:
            pass

        # Notification dans le canal général ASTT
        notif_ch = get_general_channel()
        if notif_ch:
            try:
                sent = await notif_ch.send(
                    f"🎉 Le match contre **{p['organisation']}** "
                    f"le **{p['date']} à {p.get('heure', '?')}** est **confirmé** !"
                )
                asyncio.create_task(auto_delete_after(sent, 10))
            except discord.HTTPException:
                pass

        await interaction.followup.send("✅ Proposition acceptée.", ephemeral=True)

    async def _refuse(self, interaction: discord.Interaction):
        pid = self._pid_from(interaction.data["custom_id"])
        p   = bot_data.get("proposals", {}).get(pid)
        if not p:
            await interaction.response.send_message("❌ Proposition introuvable.", ephemeral=True)
            return
        if p.get("statut") == "confirmé":
            await interaction.response.send_message("ℹ️ Cette proposition a déjà été acceptée.", ephemeral=True)
            return
        if not await self._check_perm(interaction, p["equipe_cible"]):
            return

        await interaction.response.defer()

        gc_ok = delete_calendar_event(p.get("google_event_id")) if p.get("google_event_id") else False
        bot_data["proposals"].pop(pid, None)
        save_bot_data(bot_data)

        for child in self.children:
            child.disabled = True
        updated_embed = build_proposal_embed(p, status="refused", by=interaction.user.display_name)
        try:
            await interaction.message.edit(embed=updated_embed, view=self)
        except Exception:
            pass

        try:
            new_name = f"❌ Refusé — {p['organisation']} vs ASTT — {p.get('date', '')}"
            await interaction.channel.edit(name=new_name[:100])
        except Exception:
            pass

        await interaction.followup.send("❌ Proposition refusée et supprimée du calendrier.", ephemeral=True)


# ---------------------------------------------------------------------------
# MODAL — Proposer un match (salon extérieur)
# ---------------------------------------------------------------------------

class ProposeMatchModal(discord.ui.Modal, title="📩 Proposer un match contre l'ASTT"):
    def __init__(self, bot_ref):
        super().__init__()
        self.bot_ref = bot_ref

        self.organisation = discord.ui.TextInput(
            label="Votre organisation / équipe",
            placeholder="Ex : Supa, Team Alpha, Club XYZ…",
            required=True, max_length=50,
        )
        self.date = discord.ui.TextInput(
            label="Date proposée (JJ/MM/AAAA)",
            placeholder=datetime.datetime.now(FR_TIMEZONE).strftime("%d/%m/%Y"),
            required=True,
        )
        self.heure = discord.ui.TextInput(
            label="Créneau(x)  ex: 20:30  ou  20:30,22:00",
            placeholder="20:30",
            required=True, max_length=15,
        )
        self.message = discord.ui.TextInput(
            label="Message / infos complémentaires",
            placeholder="Arène souhaitée, format de jeu, contact…",
            required=False,
            style=discord.TextStyle.paragraph, max_length=200,
        )
        for item in (self.organisation, self.date, self.heure, self.message):
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            organisation = self.organisation.value.strip()
            equipe_cible = "ASTT"
            date_str     = self.date.value.strip()
            times_raw    = self.heure.value.strip()
            note_msg     = self.message.value.strip()

            try:
                date_obj = datetime.datetime.strptime(date_str, "%d/%m/%Y").date()
            except ValueError:
                await interaction.response.send_message("❌ Format de date invalide. Utilise JJ/MM/AAAA.", ephemeral=True)
                return

            now_tz     = datetime.datetime.now(FR_TIMEZONE)
            times_list = []
            for ts in [t.strip() for t in re.split(r"[,;/ ]+", times_raw) if t.strip()][:2]:
                try:
                    t_obj = datetime.datetime.strptime(ts, "%H:%M").time()
                except ValueError:
                    await interaction.response.send_message(f"❌ Heure invalide : **{ts}**. Utilise HH:MM.", ephemeral=True)
                    return
                if FR_TIMEZONE.localize(datetime.datetime.combine(date_obj, t_obj)) <= now_tz:
                    await interaction.response.send_message(f"❌ Le créneau **{ts}** est dans le passé.", ephemeral=True)
                    return
                times_list.append(ts)

            if not times_list:
                await interaction.response.send_message("❌ Indique au moins un créneau valide.", ephemeral=True)
                return

            # Vérifier les conflits (uniquement sessions confirmées, pas les propositions en attente)
            for ts in times_list:
                conflicts = count_overlapping_confirmed(date_str, ts)
                if conflicts >= 2:
                    try:
                        t_obj   = datetime.datetime.strptime(ts, "%H:%M").time()
                        end_dt  = FR_TIMEZONE.localize(datetime.datetime.combine(date_obj, t_obj)) + datetime.timedelta(minutes=SESSION_DURATION_MINUTES)
                        end_str = end_dt.strftime("%H:%M")
                    except Exception:
                        end_str = "?"
                    await interaction.response.send_message(
                        f"❌ Le créneau **{ts}** est complet — les 2 arènes sont déjà réservées "
                        f"de **{ts}** à **{end_str}**.\nChoisis un autre horaire.",
                        ephemeral=True,
                    )
                    return

            await interaction.response.send_message(
                "✅ Votre proposition a bien été enregistrée ! L'équipe va vous revenir rapidement.", ephemeral=True
            )

            # Titre dans Google Calendar
            times_display = " ou ".join(times_list)
            cal_title = f"⏳ En attente — {organisation} vs ASTT"

            # ID fictif pour la description
            fake_id = f"ext_{int(datetime.datetime.now().timestamp())}"
            cal_event_id = create_calendar_event(
                thread_id=fake_id, title=cal_title,
                equipe=f"{organisation} → ASTT",
                arena="À définir", date_str=date_str,
                times_list=times_list,
                organisateur=f"{organisation} ({interaction.user.display_name})",
                color_id=None,
                status_note=f"En attente — Proposition de {organisation}",
            )

            # Sauvegarder la proposition
            bot_data["proposals"][fake_id] = {
                "organisation": organisation,
                "equipe_cible": "ASTT",
                "date": date_str,
                "heure": times_display,
                "times": times_list,
                "note": note_msg,
                "google_event_id": cal_event_id,
                "proposant_id": str(interaction.user.id),
            }
            save_bot_data(bot_data)

            # Créer un post dans le forum matchmaking (avec embed + boutons)
            forum_for_proposal = bot.get_channel(FORUM_CHANNEL_ID)
            forum_thread_id = None
            if isinstance(forum_for_proposal, discord.ForumChannel):
                thread_name = f"⏳ En attente — {organisation} vs ASTT — {date_str}"
                prop_embed  = build_proposal_embed(bot_data["proposals"][fake_id])
                prop_view   = ProposalForumView(fake_id)
                try:
                    twm = await forum_for_proposal.create_thread(
                        name=thread_name[:100],
                        embed=prop_embed,
                        view=prop_view,
                        auto_archive_duration=10080,
                    )
                    forum_thread_id = str(twm.thread.id)
                    bot_data["proposals"][fake_id]["forum_thread_id"] = forum_thread_id
                    save_bot_data(bot_data)
                    bot.add_view(prop_view, message_id=twm.message.id)
                except Exception as forum_err:
                    logger.warning(f"Impossible de créer le post forum pour la proposition : {forum_err}")

            # Notification dans le canal général ASTT (mention + lien, auto-supprimé)
            notif_ch = get_general_channel()
            if notif_ch and interaction.guild:
                thread_link = (
                    f"\n[➤ Voir la proposition](<https://discord.com/channels/{interaction.guild.id}/{forum_thread_id}>)"
                    if forum_thread_id else ""
                )
                try:
                    sent_msg = await notif_ch.send(
                        f"📩 Nouvelle proposition de match de **{organisation}** "
                        f"pour le **{date_str} à {times_display}** !{thread_link}"
                    )
                    asyncio.create_task(auto_delete_after(sent_msg, 10))
                except discord.HTTPException as e:
                    logger.warning(f"Notification générale impossible : {e}")

            logger.info(f"Proposition de match enregistrée : {organisation} vs ASTT — {date_str} {times_display}")

        except Exception as e:
            logger.error(f"Erreur proposition match : {e}")
            try:
                msg_err = "❌ Erreur lors de l'envoi. Réessaye."
                if not interaction.response.is_done():
                    await interaction.response.send_message(msg_err, ephemeral=True)
                else:
                    await interaction.followup.send(msg_err, ephemeral=True)
            except Exception:
                pass

# ---------------------------------------------------------------------------
# VUE — Interface de suppression conviviale
# ---------------------------------------------------------------------------

def build_delete_embed(threads_with_data: list) -> discord.Embed:
    """Construit un embed listant les sessions supprimables."""
    embed = discord.Embed(
        title="🗑️  Gestion des sessions",
        description="Sélectionnez la session à supprimer dans le menu ci-dessous.\nLa suppression retire le post Discord **et** l'événement Google Calendar.",
        color=discord.Color.red(),
    )
    for t, data in threads_with_data[:10]:
        equipe = data.get("equipe", "?")
        arena  = data.get("arena", "?")
        date   = data.get("date", "?")
        times  = " / ".join(data.get("times", []))
        gc     = "📅" if data.get("google_event_id") else "⬜"
        embed.add_field(
            name=f"{gc} {t.name[:50]}",
            value=f"Équipe : **{equipe}** · Arène : **{arena}**\n📆 {date} à {times}",
            inline=False,
        )
    if len(threads_with_data) > 10:
        embed.set_footer(text=f"… et {len(threads_with_data) - 10} session(s) supplémentaires (non affichées).")
    return embed


class ConfirmDeleteView(discord.ui.View):
    """Confirmation avant suppression définitive."""
    def __init__(self, thread, event_id, thread_id_str, thread_name):
        super().__init__(timeout=60)
        self.thread       = thread
        self.event_id     = event_id
        self.thread_id_str = thread_id_str
        self.thread_name  = thread_name

    @discord.ui.button(label="🗑️ Oui, supprimer définitivement", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        if self.event_id:
            delete_calendar_event(self.event_id)
        try:
            await self.thread.delete()
        except Exception:
            pass
        session = bot_data["sessions"].get(self.thread_id_str, {})
        general_message_id = session.get("general_message_id")
        if general_message_id and GENERAL_CHANNEL_ID:
            general_ch = bot.get_channel(GENERAL_CHANNEL_ID)
            if general_ch:
                try:
                    msg = await general_ch.fetch_message(int(general_message_id))
                    await msg.delete()
                except Exception:
                    pass
        if self.thread_id_str in bot_data["sessions"]:
            del bot_data["sessions"][self.thread_id_str]
            save_bot_data(bot_data)
        await interaction.followup.send(
            f"✅ **{self.thread_name}** supprimée (Discord + Google Calendar).", ephemeral=True
        )

    @discord.ui.button(label="↩️ Annuler", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("❌ Suppression annulée.", ephemeral=True)


class SelectAndDeleteView(discord.ui.View):
    """Select menu pour choisir la session à supprimer."""
    def __init__(self, threads_with_data: list):
        super().__init__(timeout=120)
        self.threads_with_data = threads_with_data
        options = [
            discord.SelectOption(
                label=t.name[:100],
                description=f"{data.get('date','?')} · {data.get('equipe','?')}",
                value=str(t.id),
                emoji="📅" if data.get("google_event_id") else "🎮",
            )
            for t, data in threads_with_data[:25]
        ]
        self.select = discord.ui.Select(
            placeholder="📋 Choisir la session à supprimer…",
            options=options,
        )
        self.select.callback = self.on_select
        self.add_item(self.select)

    async def on_select(self, interaction: discord.Interaction):
        chosen_id  = self.select.values[0]
        chosen_thread = discord.utils.get([t for t, _ in self.threads_with_data], id=int(chosen_id))
        if not chosen_thread:
            await interaction.response.send_message("❌ Session introuvable.", ephemeral=True)
            return
        session_data = bot_data["sessions"].get(chosen_id, {})
        event_id     = session_data.get("google_event_id")

        embed = discord.Embed(
            title="⚠️ Confirmer la suppression",
            color=discord.Color.orange(),
        )
        embed.add_field(name="Session",  value=chosen_thread.name,                inline=False)
        embed.add_field(name="Équipe",   value=session_data.get("equipe", "?"),   inline=True)
        embed.add_field(name="Arène",    value=session_data.get("arena", "?"),    inline=True)
        embed.add_field(name="Date",     value=session_data.get("date", "?"),     inline=True)
        if event_id:
            embed.set_footer(text="⚠️ L'événement Google Calendar sera également supprimé.")
        else:
            embed.set_footer(text="Aucun événement Google Calendar associé.")

        confirm_view = ConfirmDeleteView(chosen_thread, event_id, chosen_id, chosen_thread.name)
        await interaction.response.send_message(embed=embed, view=confirm_view, ephemeral=True)

# ---------------------------------------------------------------------------
# VUE PRINCIPALE — salon de création
# ---------------------------------------------------------------------------

class CreateSessionView(discord.ui.View):
    def __init__(self, bot_ref):
        super().__init__(timeout=None)
        self.bot_ref = bot_ref

    @discord.ui.button(label="🎮 Créer une session", style=discord.ButtonStyle.primary, custom_id="create_party")
    async def create_party(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            member = interaction.user
            await interaction.response.send_modal(
                CreatePartyModal(self.bot_ref, user_level=get_user_level(member), user_team=get_user_team(member))
            )
        except discord.HTTPException as e:
            await interaction.response.send_message(f"❌ Impossible d'ouvrir le formulaire.\n({e})", ephemeral=True)

    @discord.ui.button(label="🗑️ Supprimer une session", style=discord.ButtonStyle.danger, custom_id="delete_session")
    async def delete_session(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        forum_channel = bot.get_channel(FORUM_CHANNEL_ID)
        if not isinstance(forum_channel, discord.ForumChannel):
            await interaction.followup.send("❌ Canal forum introuvable.", ephemeral=True)
            return

        active_threads = [t for t in forum_channel.threads if not t.archived]
        is_admin = bool(interaction.guild and interaction.user.guild_permissions.manage_channels)

        # Admin voit tout ; sinon uniquement ses sessions
        if is_admin:
            my_threads = [(t, bot_data["sessions"].get(str(t.id), {})) for t in active_threads]
        else:
            my_threads = []
            for t in active_threads:
                try:
                    first_msg = await t.fetch_message(t.id)
                    if interaction.user.mention in first_msg.content:
                        my_threads.append((t, bot_data["sessions"].get(str(t.id), {})))
                except Exception:
                    pass

        if not my_threads:
            await interaction.followup.send(
                "📭 Aucune session à supprimer.\n*Les admins peuvent supprimer n'importe quelle session.*",
                ephemeral=True,
            )
            return

        embed = build_delete_embed(my_threads)
        view  = SelectAndDeleteView(my_threads)
        await interaction.followup.send(embed=embed, view=view, ephemeral=True)

    @discord.ui.button(label="❓ Aide", style=discord.ButtonStyle.secondary, custom_id="help_button")
    async def help_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        embed = discord.Embed(
            title="🆘 Guide d'utilisation",
            description="Organisez facilement vos sessions de jeu !",
            color=discord.Color.blue(),
        )
        embed.add_field(
            name="🎮 Créer une session",
            value=(
                "1. Cliquez sur **Créer une session**\n"
                "2. Remplissez le formulaire (équipe, niveau, arène, date, heure)\n"
                "3. Le bot crée le post + l'événement Google Calendar\n"
                "4. Si équipe = ASTT → annonce @everyone dans le général"
            ), inline=False,
        )
        embed.add_field(
            name="📅 Deux créneaux", value="Entrez `20:30` ou `20:30,22:00`.", inline=False,
        )
        embed.add_field(
            name="🗑️ Supprimer", value="Cliquez sur **Supprimer une session** et choisissez dans la liste.", inline=False,
        )
        embed.add_field(
            name="🔧 Commandes",
            value="• `/sessions` — Sessions actives\n• `/participants` — Liste ✅\n• `/sync` — Sync Google Calendar (Admin)",
            inline=False,
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

# ---------------------------------------------------------------------------
# VUE EXTERNE — sélection d'équipe puis modal
# ---------------------------------------------------------------------------

class ExternalView(discord.ui.View):
    def __init__(self, bot_ref):
        super().__init__(timeout=None)
        self.bot_ref = bot_ref

    @discord.ui.button(
        label="📩 Proposer un match contre l'ASTT",
        style=discord.ButtonStyle.success,
        custom_id="propose_match",
    )
    async def propose_match(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            await interaction.response.send_modal(ProposeMatchModal(self.bot_ref))
        except discord.HTTPException as e:
            await interaction.response.send_message(
                f"❌ Impossible d'ouvrir le formulaire.\n({e})", ephemeral=True
            )

# ---------------------------------------------------------------------------
# Messages persistants
# ---------------------------------------------------------------------------

async def setup_persistent_message():
    """Configure le message fixe dans le salon de création."""
    global bot_data
    actions_channel = bot.get_channel(ACTIONS_CHANNEL_ID)
    if not actions_channel:
        logger.error(f"Canal d'actions introuvable : {ACTIONS_CHANNEL_ID}")
        return

    # Forcer la recréation si la version de l'interface a changé
    if bot_data.get("interface_version") != INTERFACE_VERSION:
        bot_data["persistent_message_id"] = None
        bot_data["interface_version"] = INTERFACE_VERSION
        save_bot_data(bot_data)

    persistent_msg_id = bot_data.get("persistent_message_id")
    message_exists = False
    if persistent_msg_id:
        try:
            await actions_channel.fetch_message(persistent_msg_id)
            message_exists = True
            logger.info("Message persistant (création) trouvé.")
        except discord.NotFound:
            pass

    if not message_exists:
        async for m in actions_channel.history(limit=10):
            if m.author == bot.user:
                try: await m.delete()
                except discord.NotFound: pass

        gc_status = "✅ Connecté" if (GOOGLE_CALENDAR_ID and GOOGLE_CREDENTIALS_JSON) else "⚠️ Non configuré"
        embed = discord.Embed(
            title="🎮 Organisateur de Sessions",
            description=(
                "**Créez** ou **supprimez** une session via les boutons ci-dessous.\n\n"
                "Chaque session est automatiquement ajoutée au **Google Calendar**.\n"
                "La couleur du rendez-vous correspond à la couleur du rôle de l'équipe."
            ),
            color=discord.Color.green(),
        )
        embed.add_field(name="📅 Google Calendar", value=gc_status, inline=True)
        embed.add_field(name="🔧 Commandes", value="`/sessions` · `/participants` · `/sync`", inline=True)

        new_msg = await actions_channel.send(embed=embed, view=CreateSessionView(bot))
        bot_data["persistent_message_id"] = new_msg.id
        save_bot_data(bot_data)
        logger.info(f"Message persistant (création) créé : {new_msg.id}")


async def setup_external_message():
    """Configure le message fixe dans le salon extérieur (propositions de match)."""
    global bot_data
    if not EXTERNAL_CHANNEL_ID:
        logger.info("EXTERNAL_CHANNEL_ID non défini — salon extérieur désactivé.")
        return

    external_channel = bot.get_channel(EXTERNAL_CHANNEL_ID)
    if not external_channel:
        logger.warning(f"Canal extérieur introuvable : {EXTERNAL_CHANNEL_ID}")
        return

    if bot_data.get("interface_version") != INTERFACE_VERSION:
        bot_data["external_message_id"] = None

    ext_msg_id = bot_data.get("external_message_id")
    message_exists = False
    if ext_msg_id:
        try:
            await external_channel.fetch_message(ext_msg_id)
            message_exists = True
            logger.info("Message persistant (externe) trouvé.")
        except discord.NotFound:
            pass

    if not message_exists:
        async for m in external_channel.history(limit=10):
            if m.author == bot.user:
                try: await m.delete()
                except discord.NotFound: pass

        embed = discord.Embed(
            title="⚔️ Proposer un match contre l'ASTT",
            description=(
                "Vous souhaitez affronter une équipe de notre section ? C'est ici !\n\n"
                "**Comment ça marche ?**\n"
                "1. Cliquez sur **Proposer un match**\n"
                "2. Remplissez le formulaire (votre organisation, l'équipe visée, la date)\n"
                "3. Votre proposition est enregistrée sur notre **Google Calendar** avec le statut *En attente*\n"
                "4. L'équipe concernée reçoit une notification et vous recontactera\n\n"
                "*Vous pouvez viser une équipe précise ou laisser le champ vide pour toute l'ASTT.*"
            ),
            color=discord.Color.orange(),
        )
        embed.set_footer(text="Les propositions sont examinées dans les meilleurs délais.")

        try:
            new_msg = await external_channel.send(embed=embed, view=ExternalView(bot))
            bot_data["external_message_id"] = new_msg.id
            save_bot_data(bot_data)
            logger.info(f"Message persistant (externe) créé : {new_msg.id}")
        except discord.Forbidden:
            logger.error(
                f"Permission refusée pour écrire dans le canal externe {EXTERNAL_CHANNEL_ID}. "
                "Vérifie que le bot a le droit 'Envoyer des messages' dans ce salon."
            )

# ---------------------------------------------------------------------------
# Commandes slash
# ---------------------------------------------------------------------------

class ConfirmProposalView(discord.ui.View):
    """Boutons Accepter / Refuser pour une proposition spécifique."""
    def __init__(self, proposal_id: str, proposal: dict, equipe_name: str):
        super().__init__(timeout=120)
        self.proposal_id  = proposal_id
        self.proposal     = proposal
        self.equipe_name  = equipe_name

    @discord.ui.button(label="✅ Accepter", style=discord.ButtonStyle.success)
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        p        = self.proposal
        event_id = p.get("google_event_id")

        new_title = f"✅ Confirmé — {p['organisation']} vs ASTT"
        gc_ok = update_calendar_event(
            event_id,
            new_title=new_title,
            new_status_note=f"CONFIRMÉ — accepté par {interaction.user.display_name}",
        )

        # Mettre à jour la proposition en mémoire
        bot_data["proposals"][self.proposal_id]["statut"] = "confirmé"
        bot_data["proposals"][self.proposal_id]["traité_par"] = interaction.user.display_name
        save_bot_data(bot_data)

        # Désactiver les boutons
        for child in self.children:
            child.disabled = True
        try:
            await interaction.message.edit(view=self)
        except Exception:
            pass

        gc_line = "📅 Google Calendar mis à jour." if gc_ok else "⚠️ Mise à jour Google Calendar échouée."
        embed = discord.Embed(
            title="✅ Proposition acceptée",
            color=discord.Color.green(),
        )
        embed.add_field(name="Adversaire",  value=p["organisation"],   inline=True)
        embed.add_field(name="Date / Heure",value=f"{p['date']} à {p['heure']}", inline=True)
        embed.set_footer(text=f"Accepté par {interaction.user.display_name} • {gc_line}")
        await interaction.followup.send(embed=embed, ephemeral=True)

        # Mettre à jour le post de forum de la proposition si existant
        forum_thread_id = p.get("forum_thread_id")
        if forum_thread_id:
            forum_thread = bot.get_channel(int(forum_thread_id))
            if forum_thread:
                try:
                    new_name = f"✅ Confirmé — {p['organisation']} vs ASTT — {p.get('date', '')}"
                    await forum_thread.edit(name=new_name[:100])
                except Exception:
                    pass
                try:
                    updated_embed = build_proposal_embed(p, status="accepted", by=interaction.user.display_name)
                    async for msg in forum_thread.history(limit=1, oldest_first=True):
                        await msg.edit(embed=updated_embed, view=None)
                except Exception:
                    pass

        # Notifier dans le canal général ASTT
        notif_ch = get_general_channel()
        if notif_ch:
            try:
                sent_msg = await notif_ch.send(
                    f"🎉 Le match contre **{p['organisation']}** le **{p['date']} à {p.get('heure', '?')}** est **confirmé** !"
                )
                asyncio.create_task(auto_delete_after(sent_msg, 10))
            except discord.HTTPException:
                pass

    @discord.ui.button(label="❌ Refuser", style=discord.ButtonStyle.danger)
    async def refuse(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        p        = self.proposal
        event_id = p.get("google_event_id")

        # Supprimer l'événement Google Calendar
        gc_ok = delete_calendar_event(event_id) if event_id else False

        # Retirer la proposition
        if self.proposal_id in bot_data["proposals"]:
            del bot_data["proposals"][self.proposal_id]
            save_bot_data(bot_data)

        # Désactiver les boutons
        for child in self.children:
            child.disabled = True
        try:
            await interaction.message.edit(view=self)
        except Exception:
            pass

        # Mettre à jour le post de forum de la proposition si existant
        forum_thread_id = p.get("forum_thread_id")
        if forum_thread_id:
            forum_thread = bot.get_channel(int(forum_thread_id))
            if forum_thread:
                try:
                    new_name = f"❌ Refusé — {p['organisation']} vs ASTT — {p.get('date', '')}"
                    await forum_thread.edit(name=new_name[:100])
                except Exception:
                    pass
                try:
                    updated_embed = build_proposal_embed(p, status="refused", by=interaction.user.display_name)
                    async for msg in forum_thread.history(limit=1, oldest_first=True):
                        await msg.edit(embed=updated_embed, view=None)
                except Exception:
                    pass

        gc_line = "📅 Événement supprimé de Google Calendar." if gc_ok else "⚠️ Suppression Google Calendar échouée (ou non configuré)."
        embed = discord.Embed(
            title="❌ Proposition refusée",
            color=discord.Color.red(),
        )
        embed.add_field(name="Adversaire",  value=p["organisation"],   inline=True)
        embed.add_field(name="Date / Heure",value=f"{p['date']} à {p['heure']}", inline=True)
        embed.set_footer(text=f"Refusé par {interaction.user.display_name} • {gc_line}")
        await interaction.followup.send(embed=embed, ephemeral=True)


def build_proposals_embeds(pending: list) -> list:
    """Construit la liste d'embeds (un par proposition) pour l'affichage /conf."""
    embeds_views = []
    for pid, p in pending:
        embed = discord.Embed(
            title=f"📬 Proposition — {p['organisation']} vs ASTT",
            color=discord.Color.orange(),
        )
        embed.add_field(name="🏢 Adversaire",    value=p["organisation"],             inline=True)
        embed.add_field(name="📅 Date / Heure",  value=f"{p['date']} à {p['heure']}", inline=True)
        if p.get("note"):
            embed.add_field(name="💬 Message", value=p["note"], inline=False)
        gc_status = "📅 Sur Google Calendar" if p.get("google_event_id") else "⬜ Non synchronisé"
        embed.set_footer(text=gc_status)
        view = ConfirmProposalView(pid, p, "ASTT")
        embeds_views.append((embed, view))
    return embeds_views


@bot.tree.command(name="conf", description="Confirmer ou refuser les demandes de match en attente")
async def confirm_proposals(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    try:
        is_admin = bool(interaction.guild and interaction.user.guild_permissions.manage_channels)
        if not is_admin:
            user_team = get_user_team(interaction.user)
            if user_team != "ASTT":
                await interaction.followup.send(
                    "❌ Tu dois faire partie de l'ASTT pour utiliser cette commande.",
                    ephemeral=True,
                )
                return

        # Purger les propositions dont l'événement Google Calendar a été supprimé manuellement
        service = get_calendar_service()
        orphans = []
        for pid, p in list(bot_data.get("proposals", {}).items()):
            event_id = p.get("google_event_id")
            if event_id and service and GOOGLE_CALENDAR_ID:
                try:
                    service.events().get(calendarId=GOOGLE_CALENDAR_ID, eventId=event_id).execute()
                except HttpError as he:
                    if he.resp.status == 404:
                        orphans.append(pid)
                except Exception:
                    pass
        if orphans:
            for pid in orphans:
                bot_data["proposals"].pop(pid, None)
            save_bot_data(bot_data)
            logger.info(f"Propositions orphelines supprimées : {orphans}")

        # Toutes les propositions non confirmées
        proposals = bot_data.get("proposals", {})
        pending = [(pid, p) for pid, p in proposals.items() if p.get("statut") != "confirmé"]

        if not pending:
            await interaction.followup.send("📭 Aucune proposition en attente.", ephemeral=True)
            return

        # En-tête
        s = "s" if len(pending) > 1 else ""
        header = discord.Embed(
            title=f"📋 Propositions en attente — ASTT",
            description=f"{len(pending)} proposition{s} trouvée{s}.\nUtilise **Accepter** ou **Refuser** pour chacune.",
            color=discord.Color.blurple(),
        )
        await interaction.followup.send(embed=header, ephemeral=True)

        # Envoyer une carte par proposition (max 10)
        embeds_views = build_proposals_embeds(pending[:10])
        for embed, view in embeds_views:
            await interaction.followup.send(embed=embed, view=view, ephemeral=True)

        if len(pending) > 10:
            await interaction.followup.send(
                f"*… et {len(pending) - 10} proposition(s) supplémentaire(s) non affichée(s). Traite celles-ci d'abord.*",
                ephemeral=True,
            )
    except Exception as e:
        logger.error(f"Erreur /conf : {e}")
        await interaction.followup.send("❌ Erreur lors du chargement des propositions.", ephemeral=True)


@bot.tree.command(name="sessions", description="Voir les sessions de jeu prévues")
async def list_sessions(interaction: discord.Interaction):
    try:
        forum_channel = bot.get_channel(FORUM_CHANNEL_ID)
        if not forum_channel:
            await interaction.response.send_message("❌ Canal forum introuvable.", ephemeral=True)
            return
        active = [t for t in forum_channel.threads if not t.archived]
        if not active:
            await interaction.response.send_message("📅 Aucune session active.", ephemeral=True)
            return
        lines = [
            f"• [{t.name}](https://discord.com/channels/{interaction.guild.id}/{t.id})"
            if interaction.guild else f"• {t.name}"
            for t in active[:10]
        ]
        resp = "🎮 **Sessions actives :**\n" + "\n".join(lines)
        if len(active) > 10:
            resp += f"\n*… et {len(active) - 10} autres*"
        await interaction.response.send_message(resp, ephemeral=True)
    except Exception as e:
        logger.error(f"Erreur /sessions : {e}")
        await interaction.response.send_message("❌ Erreur.", ephemeral=True)


@bot.tree.command(name="participants", description="Afficher les participants ✅ de cette session")
async def list_participants(interaction: discord.Interaction):
    try:
        if not isinstance(interaction.channel, discord.Thread) or interaction.channel.parent_id != FORUM_CHANNEL_ID:
            await interaction.response.send_message("❌ Utilise cette commande dans un fil de session.", ephemeral=True)
            return
        thread = interaction.channel
        try:
            initial_msg = await thread.fetch_message(thread.id)
        except discord.NotFound:
            await interaction.response.send_message("❌ Message de session introuvable.", ephemeral=True)
            return
        participants = []
        for reaction in initial_msg.reactions:
            if str(reaction.emoji) == "✅":
                async for user in reaction.users():
                    if not user.bot:
                        participants.append(user)
                break
        if not participants:
            await interaction.response.send_message("📋 **Participants**\n\nAucun participant pour l'instant.")
        else:
            s = "s" if len(participants) > 1 else ""
            lines = "\n".join(f"• {u.mention}" for u in participants)
            await interaction.response.send_message(f"📋 **Participants** ({len(participants)} personne{s})\n\n{lines}")
    except Exception as e:
        logger.error(f"Erreur /participants : {e}")
        await interaction.response.send_message("❌ Erreur.", ephemeral=True)


@bot.tree.command(name="sync", description="Synchroniser Discord ↔ Google Calendar (Admin)")
@app_commands.checks.has_permissions(manage_channels=True)
async def sync_calendar(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    try:
        forum_channel = bot.get_channel(FORUM_CHANNEL_ID)
        if not isinstance(forum_channel, discord.ForumChannel):
            await interaction.followup.send("❌ Canal forum introuvable.", ephemeral=True)
            return
        if not get_calendar_service():
            await interaction.followup.send("⚠️ Google Calendar non configuré.", ephemeral=True)
            return

        report     = []
        cal_events = get_future_calendar_events()
        cal_map    = {}
        for ev in cal_events:
            m = re.search(r"discord_thread_id:(\d+)", ev.get("description", ""))
            if m:
                cal_map[m.group(1)] = ev

        now_tz = datetime.datetime.now(FR_TIMEZONE)
        for thread in [t for t in forum_channel.threads if not t.archived]:
            tid     = str(thread.id)
            session = bot_data["sessions"].get(tid, {})
            event_id = session.get("google_event_id")

            # Nettoyage sessions passées (+1 jour)
            date_str = session.get("date")
            times    = session.get("times", [])
            if date_str and times:
                try:
                    d  = datetime.datetime.strptime(date_str, "%d/%m/%Y").date()
                    t  = datetime.datetime.strptime(times[-1], "%H:%M").time()
                    dt = FR_TIMEZONE.localize(datetime.datetime.combine(d, t))
                    if (now_tz - dt).total_seconds() > 1 * 86400:
                        general_message_id = session.get("general_message_id")
                        await thread.delete()
                        if general_message_id and GENERAL_CHANNEL_ID:
                            general_ch = bot.get_channel(GENERAL_CHANNEL_ID)
                            if general_ch:
                                try:
                                    msg = await general_ch.fetch_message(int(general_message_id))
                                    await msg.delete()
                                except Exception:
                                    pass
                        if tid in bot_data["sessions"]:
                            del bot_data["sessions"][tid]
                        report.append(f"🗑️ Supprimé (passé) : **{thread.name}**")
                        continue
                except Exception:
                    pass

            # Synchronisation avec Google Calendar
            if event_id:
                cal_ev = cal_map.get(tid)
                if not cal_ev:
                    if not thread.name.startswith("[ANNULÉ]"):
                        new_name = f"[ANNULÉ] {thread.name}"[:100]
                        await thread.edit(name=new_name)
                        report.append(f"❌ Marqué [ANNULÉ] : **{thread.name}**")
                else:
                    google_title = cal_ev.get("summary", "")
                    if google_title and google_title != thread.name and not thread.name.startswith("[ANNULÉ]"):
                        await thread.edit(name=google_title[:100])
                        report.append(f"✏️ Titre mis à jour : **{google_title}**")

        save_bot_data(bot_data)
        if report:
            await interaction.followup.send("📋 **Rapport /sync :**\n" + "\n".join(report), ephemeral=True)
        else:
            await interaction.followup.send("✅ Tout est à jour, rien à modifier.", ephemeral=True)
    except Exception as e:
        logger.error(f"Erreur /sync : {e}")
        await interaction.followup.send(f"❌ Erreur : {e}", ephemeral=True)


@sync_calendar.error
async def sync_error(interaction: discord.Interaction, error):
    if isinstance(error, app_commands.MissingPermissions):
        await interaction.response.send_message("❌ Commande réservée aux administrateurs.", ephemeral=True)

# ---------------------------------------------------------------------------
# Nettoyage automatique (tous les jours à minuit)
# ---------------------------------------------------------------------------

@tasks.loop(time=datetime.time(hour=0, minute=0, tzinfo=FR_TIMEZONE))
async def clean_old_threads():
    try:
        now = datetime.datetime.now(FR_TIMEZONE)
        forum_channel = bot.get_channel(FORUM_CHANNEL_ID)
        if not isinstance(forum_channel, discord.ForumChannel):
            return
        for thread in forum_channel.threads:
            try:
                m = re.search(r"(\d{2}/\d{2}/\d{4}) à (.+)", thread.name)
                if m:
                    date_str = m.group(1)
                    last_t   = re.findall(r"\d{2}:\d{2}", m.group(2))[-1]
                    d = datetime.datetime.strptime(date_str, "%d/%m/%Y").date()
                    t = datetime.datetime.strptime(last_t, "%H:%M").time()
                    dt = FR_TIMEZONE.localize(datetime.datetime.combine(d, t))
                    if (now - dt).total_seconds() > 1 * 86400:
                        tid     = str(thread.id)
                        session = bot_data["sessions"].get(tid, {})
                        general_message_id = session.get("general_message_id")
                        await thread.delete()
                        if general_message_id and GENERAL_CHANNEL_ID:
                            general_ch = bot.get_channel(GENERAL_CHANNEL_ID)
                            if general_ch:
                                try:
                                    msg = await general_ch.fetch_message(int(general_message_id))
                                    await msg.delete()
                                except Exception:
                                    pass
                        if tid in bot_data["sessions"]:
                            del bot_data["sessions"][tid]
                            save_bot_data(bot_data)
                        logger.info(f"Thread expiré supprimé : {thread.name}")
            except Exception as e:
                logger.warning(f"Erreur nettoyage {thread.name} : {e}")
    except Exception as e:
        logger.error(f"Erreur nettoyage global : {e}")


@clean_old_threads.before_loop
async def before_clean():
    await bot.wait_until_ready()

# ---------------------------------------------------------------------------
# Événements
# ---------------------------------------------------------------------------

@bot.event
async def on_ready():
    logger.info(f"Connecté : {bot.user} (ID: {bot.user.id})")
    bot.add_view(CreateSessionView(bot))
    bot.add_view(ExternalView(bot))
    # Réenregistrer les vues persistantes des propositions existantes (pour survivre aux redémarrages)
    for pid, p in bot_data.get("proposals", {}).items():
        if p.get("statut") != "confirmé":
            bot.add_view(ProposalForumView(pid))
    await setup_persistent_message()
    await setup_external_message()
    try:
        synced = await bot.tree.sync()
        logger.info(f"Synchronisé {len(synced)} commande(s) slash")
    except Exception as e:
        logger.error(f"Erreur synchronisation : {e}")
    if not clean_old_threads.is_running():
        clean_old_threads.start()

# ---------------------------------------------------------------------------
# Flask keep-alive
# ---------------------------------------------------------------------------

app = Flask("")

@app.route("/")
def home():
    return "Bot Discord opérationnel."

@app.route("/health")
def health():
    return {"status": "ok", "bot_connected": bot.is_ready()}

def run_flask():
    try:
        app.run(host="0.0.0.0", port=8080, debug=False, use_reloader=False)
    except OSError as e:
        logger.warning(f"Flask port 8080 indisponible : {e}")

if __name__ == "__main__":
    threading.Thread(target=run_flask, daemon=True).start()
    logger.info("Serveur Flask démarré en arrière-plan")
    logger.info("Démarrage du bot Discord...")
    bot.run(TOKEN)
