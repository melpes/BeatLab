import asyncio
import os
import discord

intents = discord.Intents.none()
intents.guilds = True
intents.message_content = True
intents.guild_messages = True

# Stable keys are part of persistent Discord button IDs.
GAMES = {
    "sdvx": ("SOUND VOLTEX", "SDVX", "사볼"),
    "maimai": ("maimai", "마이마이"),
    "chuni": ("CHUNITHM", "츄니즘"),
    "iidx": ("IIDX", "beatmania IIDX"),
    "pump": ("PUMP", "PUMP IT UP", "펌프"),
    "djmax": ("DJMAX", "디제이맥스"),
    "osu": ("osu!", "osu"),
    "mobile": ("모바일 리겜", "모바일 리듬게임"),
    "other": ("기타 리겜", "기타 리듬게임"),
}
PANEL = "🎮 플레이하는 리듬게임"
panel_lock = asyncio.Lock()
role_lock = asyncio.Lock()


def normalize(name):
    return "".join(name.casefold().split())


def matches(role, key):
    return normalize(role.name) in {normalize(n) for n in GAMES[key]}


def safe_role(guild, role, key):
    # Never turn a game button into an invitation to a restricted channel.
    return (role is not None and matches(role, key) and not role.managed
            and not role.is_default() and not role.permissions.value
            and guild.me.guild_permissions.manage_roles and role < guild.me.top_role
            and not any(ch.overwrites_for(role).pair()[0].value for ch in guild.channels))


def own_guild(guild):
    source = client.get_channel(source_id)
    return guild is not None and source is not None and source.guild.id == guild.id


class GameButton(discord.ui.DynamicItem[discord.ui.Button],
                 template=r"beatlab:game:(?P<key>[a-z0-9]+):(?P<rid>[0-9]+)"):
    def __init__(self, key, rid):
        self.key, self.rid = key, rid
        super().__init__(discord.ui.Button(
            label=GAMES[key][0], style=discord.ButtonStyle.secondary,
            custom_id=f"beatlab:game:{key}:{rid}"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["key"], int(match["rid"]))

    async def callback(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            async with role_lock:
                result = await toggle(interaction, self.key, self.rid)
        except discord.HTTPException:
            result = "변경하지 못했어요. 운영진에게 봇의 역할 관리 권한과 순서 확인을 요청해주세요."
        await interaction.followup.send(result, ephemeral=True,
                                        allowed_mentions=discord.AllowedMentions.none())


async def toggle(interaction, key, rid):
    guild = interaction.guild
    if not own_guild(guild) or interaction.message.author.id != client.user.id:
        return "이 서버의 역할 선택 게시물을 이용해주세요."
    member = await guild.fetch_member(interaction.user.id)
    role = guild.get_role(rid)
    if not safe_role(guild, role, key):
        return "이 역할은 현재 선택할 수 없어요. 운영진에게 역할 설정 확인을 요청해주세요."
    if role in member.roles:
        await member.remove_roles(role, reason="본인 게임 역할 선택 해제")
        return f"➖ {role.name} 역할을 해제했어요."
    await member.add_roles(role, reason="본인 게임 역할 선택")
    return f"✅ {role.name} 역할을 받았어요."


async def publish_panel(ch):
    guild = ch.guild
    perms = ch.permissions_for(guild.me)
    if not (perms.read_message_history and perms.embed_links and guild.me.guild_permissions.manage_roles):
        return "봇에 역할 관리, 이 채널의 메시지 기록 보기 및 링크 첨부 권한이 필요합니다."
    old = None
    async for msg in ch.history(limit=100):
        if msg.author.id == client.user.id and msg.embeds and msg.embeds[0].title == PANEL:
            old = msg
            break
    view = discord.ui.View(timeout=None)
    skipped = []
    for key, names in GAMES.items():
        candidates = [r for r in guild.roles if matches(r, key)]
        if not candidates:
            role = await guild.create_role(name=names[0], permissions=discord.Permissions.none(),
                                           reason="운영자 요청으로 게임 표시용 역할 생성")
        else:
            role = candidates[0]
        if len(candidates) > 1 or not safe_role(guild, role, key):
            skipped.append(names[0])
            continue
        view.add_item(GameButton(key, role.id))
    embed = discord.Embed(title=PANEL, colour=0x00B9CA,
                          description="즐기는 게임을 모두 골라주세요.\n버튼을 다시 누르면 해당 역할만 해제돼요.")
    embed.set_footer(text="복수 선택 가능 · 선택 결과는 본인에게만 표시됩니다")
    if old:
        await old.edit(embed=embed, view=view)
    elif view.children:
        await ch.send(embed=embed, view=view)
    if skipped:
        return "버튼 제외 (중복 이름, 권한 또는 역할 순서 확인) — " + ", ".join(skipped)


class BeatClient(discord.Client):
    async def setup_hook(self):
        self.add_dynamic_items(GameButton)


client = BeatClient(intents=intents, max_messages=None)
seen = set()
source_id = target_id = 0
failed = False

@client.event
async def on_message(message):
    if (message.author.bot or message.content.strip() != "!역할설정"
            or not own_guild(message.guild)
            or not isinstance(message.channel, discord.TextChannel)
            or not message.author.guild_permissions.manage_roles):
        return
    ch = message.channel
    # Only allow the roles channel, even when a command is pasted elsewhere.
    if "".join(c for c in ch.name if c.isalnum()) != "역할선택":
        return
    try:
        async with panel_lock:
            warning = await publish_panel(ch)
        if warning:
            await ch.send(warning, allowed_mentions=discord.AllowedMentions.none())
    except discord.HTTPException as exc:
        print("역할 설정 오류", exc.status, exc.code)
        if ch.permissions_for(ch.guild.me).send_messages:
            await ch.send("역할을 설정하지 못했습니다. 봇 권한과 역할 순서를 확인하세요.")


def settings():
    token, forum, chat = (os.getenv(k, '').strip() for k in
        ('DISCORD_BOT_TOKEN', 'FORUM_ID', 'CHAT_ID'))
    if not token or not token.isascii() or not token.isprintable() or any(c.isspace() for c in token):
        raise SystemExit('DISCORD_BOT_TOKEN 설정을 확인하세요.')
    if forum == chat or not all(x.isascii() and x.isdecimal() and 15 <= len(x) <= 20 for x in (forum,chat)):
        raise SystemExit('FORUM_ID와 CHAT_ID에 서로 다른 채널 ID를 넣어주세요.')
    return token, int(forum), int(chat)

def channels():
    src, dst = client.get_channel(source_id), client.get_channel(target_id)
    if not isinstance(src, discord.ForumChannel) or not isinstance(dst, discord.TextChannel):
        raise ValueError("채널 ID, 봇 초대 및 채널 보기 권한을 확인하세요. 첫 채널은 포럼, 둘째는 텍스트여야 합니다.")
    if src.guild.id != dst.guild.id:
        raise ValueError("두 채널은 같은 서버에 있어야 합니다.")
    for ch, checks in [(src, ('view_channel','read_message_history')), (dst, ('view_channel','send_messages','embed_links'))]:
        perms = ch.permissions_for(ch.guild.me)
        missing = [p for p in checks if not getattr(perms,p)]
        if missing:
            raise ValueError(f"#{ch.name} 권한 부족 {missing}")
    return src, dst

def card(thread, msg):
    embed = discord.Embed(title=discord.utils.escape_markdown(thread.name)[:256],
                          url=msg.jump_url, colour=0x00B9CA)
    embed.set_author(name=msg.author.display_name,icon_url=str(msg.author.display_avatar.url))
    tags = ' · '.join(t.name for t in thread.applied_tags)
    if tags:
        embed.set_footer(text=tags)
    body = msg.content.strip()
    if body:
        embed.description = body if len(body) <= 4096 else body[:4070] + '…\n(전체 본문은 제목 클릭)' 
    for a in msg.attachments:
        if (a.content_type or '').startswith('image/'):
            embed.set_image(url=a.url)
            break
    return embed

@client.event
async def on_ready():
    try:
        src,dst=channels()
    except ValueError as exc:
        print(exc, "FORUM_ID, CHAT_ID 확인 후 재배포")
        global failed
        failed = True
        await client.close()
        return
    print(f"연결 완료 — {src.guild.name} / #{src.name} → #{dst.name} | 새 게시글 대기 중 (종료 Ctrl+C)")

@client.event
async def on_thread_create(thread):
    if thread.parent_id != source_id or thread.id in seen:
        return
    seen.add(thread.id)
    try:
        _,dst=channels()
        for delay in (0,1,3):
            if delay:
                await asyncio.sleep(delay)
            try:
                first = await thread.fetch_message(thread.id)
                break
            except discord.NotFound:
                if delay == 3:
                    print("글이 삭제되었거나 첫 메시지를 찾을 수 없습니다.")
                    return
        await dst.send(embed=card(thread,first), allowed_mentions=discord.AllowedMentions.none())
        print("성과 카드 전송 완료",thread.id)
    except (discord.HTTPException,ValueError) as exc:
        print("카드 전송 실패",exc)


if __name__ == '__main__':
    token, source_id, target_id = settings()
    try:
        client.run(token)
    except discord.LoginFailure:
        raise SystemExit('DISCORD_BOT_TOKEN 인증 실패') from None
    except discord.PrivilegedIntentsRequired:
        raise SystemExit('Bot > Message Content Intent 활성화 필요') from None
    if failed:
        raise SystemExit(1)
