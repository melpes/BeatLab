import asyncio
import os
import discord

intents = discord.Intents.none()
intents.guilds = True
intents.message_content = True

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
DEFAULT_LABELS = ("SDVX", "maimai", "CHUNITHM", "IIDX", "PUMP", "DJMAX", "기타 리겜")
PANEL = "🎮 플레이하는 리듬게임"
panel_lock = asyncio.Lock()
role_lock = asyncio.Lock()


def normalize(name):
    return "".join(name.casefold().split())


def matches(role, key):
    return normalize(role.name) in {normalize(n) for n in GAMES[key]}


def safe_role(guild, role, key):
    # Never turn a game button into an invitation to a restricted channel.
    return (role is not None and (key in ("custom", "v2") or matches(role, key)) and not role.managed
            and not role.is_default() and not role.permissions.value
            and guild.me.guild_permissions.manage_roles and role < guild.me.top_role
            and not any(ch.overwrites_for(role).pair()[0].value for ch in guild.channels))


def own_guild(guild):
    source = client.get_channel(source_id)
    return guild is not None and source is not None and source.guild.id == guild.id


class GameButton(discord.ui.DynamicItem[discord.ui.Button],
                 template=r"beatlab:game:(?P<key>[a-z0-9]+):(?P<rid>[0-9]+)"):
    def __init__(self, key, rid, label=None):
        self.key, self.rid = key, rid
        super().__init__(discord.ui.Button(
            label=label or GAMES[key][0], style=discord.ButtonStyle.secondary,
            custom_id=f"beatlab:game:{key}:{rid}"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["key"], int(match["rid"]), item.label)

    async def callback(self, interaction):
        await show_personal(interaction, self.key, self.rid)


def personal_view(items, member, panel_id):
    view = discord.ui.View(timeout=600)
    owned = {role.id for role in member.roles}
    for label, rid in items:
        active = rid in owned
        button = discord.ui.Button(label=label, emoji="✅" if active else None,
            style=discord.ButtonStyle.success if active else discord.ButtonStyle.secondary)
        async def choose(it, selected=rid):
            if it.user.id != member.id:
                return await it.response.send_message("본인의 선택판을 열어주세요.", ephemeral=True)
            await it.response.defer()
            try:
                async with role_lock:
                    current = await it.channel.fetch_message(panel_id)
                    if current.author.id != client.user.id or panel_buttons(current) != items:
                        return await it.edit_original_response(content="목록이 바뀌었어요. 공용 선택판을 다시 열어주세요.", view=None)
                    result = await toggle(it, "v2", selected)
                    updated = await it.guild.fetch_member(it.user.id)
                    await it.edit_original_response(content=personal_text(result),
                        view=personal_view(items, updated, panel_id),
                        allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException:
                await it.followup.send("역할 상태를 확인하지 못했어요. 공용 선택판에서 다시 확인해주세요.", ephemeral=True)
        button.callback = choose
        view.add_item(button)
    return view


def personal_text(result):
    return result + "\n🟢 체크된 게임은 보유 중입니다. 버튼으로 추가하거나 해제하세요. (10분간 사용)"


async def show_personal(it, key=None, rid=None):
    await it.response.defer(ephemeral=True, thinking=True)
    if not own_guild(it.guild) or it.message.author.id != client.user.id:
        return await it.edit_original_response(content="이 서버의 역할 선택판을 이용해주세요.")
    try:
        async with role_lock:
            items = panel_buttons(it.message)
            result = await toggle(it, key, rid) if rid is not None else "🎮 내 게임 역할"
            member = await it.guild.fetch_member(it.user.id)
            await it.edit_original_response(content=personal_text(result),
                view=personal_view(items, member, it.message.id),
                allowed_mentions=discord.AllowedMentions.none())
    except discord.HTTPException:
        await it.edit_original_response(content="역할 상태를 확인하지 못했어요. 봇 권한과 역할 순서를 확인해주세요.")


class InspectButton(discord.ui.DynamicItem[discord.ui.Button], template=r"beatlab:inspect"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="내 역할 보기", style=discord.ButtonStyle.primary,
                                          custom_id="beatlab:inspect"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction):
        await show_personal(interaction)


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


def panel_buttons(message):
    return [(b.label, int(b.custom_id.split(":")[-1]))
            for row in message.components for b in row.children
            if (getattr(b, "custom_id", "") or "").startswith("beatlab:game:")]


async def find_panel(ch):
    async for msg in ch.history(limit=None):
        if msg.author.id == client.user.id and msg.embeds and panel_buttons(msg):
            return msg


async def publish_panel(ch, command="/역할설정", value="", expected=None):
    guild = ch.guild
    old = await find_panel(ch)
    if expected is not None and (not old or expected != (old.id, panel_buttons(old))):
        return "편집 중 목록이 바뀌었어요. /역할목록 을 다시 열어주세요."
    if old is None and command != "/역할설정":
        return "먼저 /역할설정 으로 선택판을 만들어주세요."
    if old:
        embed = old.embeds[0].copy()
    else:
        embed = discord.Embed(title=PANEL, colour=0x00B9CA,
            description="즐기는 게임을 모두 골라주세요.\n버튼을 다시 누르면 해당 역할만 해제돼요.")
        embed.set_footer(text="복수 선택 가능 · 선택 결과는 본인에게만 표시됩니다")
    if command in ("/역할문구", "/역할제목", "/역할하단"):
        limit = {"/역할제목":120, "/역할문구":1500, "/역할하단":250}[command]
        if not value or len(value) > limit:
            return f"{command} 뒤에 1~{limit}자의 문구를 입력해주세요."
        if command == "/역할제목":
            embed.title = value
        elif command == "/역할문구":
            embed.description = value
        elif value == "-":
            embed.remove_footer()
        else:
            embed.set_footer(text=value)
        await old.edit(embed=embed, allowed_mentions=discord.AllowedMentions.none())
        return

    previous = {normalize(label): rid for label, rid in panel_buttons(old)} if old else {}
    if command == "/역할목록":
        labels = [s.strip() for s in value.replace("\n", ",").split(",") if s.strip()]
        if (not 1 <= len(labels) <= 25 or any(not label or len(label)>35 or
                "\n" in label or "<@" in label for label in labels)
                or len(set(map(normalize, labels))) != len(labels)):
            return "게임 이름을 중복 없이 한 줄에 하나씩 입력해주세요. 최대 25개, 이름당 35자입니다."
    elif old:
        labels = [label for label, _ in panel_buttons(old)]
    else:
        labels = list(DEFAULT_LABELS)

    plan = []
    skipped = []
    unique = set()
    for label in labels:
        alias = next((k for k,names in GAMES.items() if normalize(label) in
                      {normalize(n) for n in names}), None)
        identity = ('alias',alias) if alias else ('name',normalize(label))
        if identity in unique:
            return "같은 게임의 이름과 별칭은 하나만 넣어주세요."
        unique.add(identity)
        rid = previous.get(normalize(label))
        role = guild.get_role(rid) if rid else None
        candidates = [role] if role else [r for r in guild.roles if
            normalize(r.name)==normalize(label) or (alias and matches(r, alias))]
        role = candidates[0] if candidates else None
        if role and (len(candidates)>1 or not safe_role(guild, role, "custom")):
            skipped.append(label)
            continue
        plan.append((label,role))
    if skipped and old:
        return "변경 보류 (중복 이름, 권한 또는 역할 순서 확인) — " + ", ".join(skipped)
    view = discord.ui.View(timeout=None)
    used = set()
    for label, role in plan:
        if role is None:
            role = await guild.create_role(name=label, permissions=discord.Permissions.none(),
                                           reason="운영자 요청으로 게임 표시용 역할 생성")
        if role.id in used:
            return "같은 역할을 가리키는 버튼이 중복되어 선택판을 유지했습니다."
        used.add(role.id)
        view.add_item(GameButton("v2", role.id, label))
    if 0 < len(view.children) < 25:
        view.add_item(InspectButton())
    if old:
        await old.edit(embed=embed, view=view)
    elif view.children:
        await ch.send(embed=embed, view=view)
    if skipped:
        return "버튼 제외 (중복 이름, 권한 또는 역할 순서 확인) — " + ", ".join(skipped)


class BeatClient(discord.Client):
    async def setup_hook(self):
        self.add_dynamic_items(GameButton, InspectButton)


client = BeatClient(intents=intents, max_messages=None)
seen = set()
source_id = target_id = 0
failed = False

tree = discord.app_commands.CommandTree(client)
synced_guilds = set()
sync_lock = asyncio.Lock()


async def register_commands(guild):
    async with sync_lock:
        if guild.id in synced_guilds:
            return
        tree.copy_global_to(guild=guild)
        try:
            synced = await tree.sync(guild=guild)
        except discord.HTTPException as exc:
            print("슬래시 명령 등록 실패", exc.status, exc.code, str(exc)[:500],
                  "봇 설치 범위 applications.commands 확인")
            return
        synced_guilds.add(guild.id)
        print(f"슬래시 명령 등록 완료 ({len(synced)}개) — {guild.name}")


def missing_permissions(ch):
    perms = ch.permissions_for(ch.guild.me)
    checks = [(perms.view_channel, "채널 보기"), (perms.send_messages, "메시지 보내기"),
              (perms.read_message_history, "메시지 기록 보기"), (perms.embed_links, "링크 첨부"),
              (ch.guild.me.guild_permissions.manage_roles, "서버의 역할 관리")]
    return [label for allowed, label in checks if not allowed]


async def execute(it, command, value="", channel=None, expected=None):
    await it.response.defer(ephemeral=True, thinking=True)
    ch = channel or it.channel
    permissions = it.user.guild_permissions
    if not own_guild(it.guild) or not isinstance(ch, discord.TextChannel) or ch.guild.id != it.guild_id:
        result = "이 서버의 일반 텍스트 채널을 선택해주세요. 포럼이나 스레드에서는 사용할 수 없어요."
    elif not permissions.manage_roles or (command == "/역할목록" and not permissions.manage_guild):
        result = "역할 관리 권한이 필요합니다. 목록 변경에는 서버 관리 권한도 필요합니다."
    elif not ch.permissions_for(it.user).view_channel:
        result = "본인이 볼 수 있는 채널을 선택해주세요."
    elif missing := missing_permissions(ch):
        result = f"{ch.mention}에서 봇에 필요한 권한 — " + ", ".join(missing)
    else:
        async with panel_lock:
            result = await publish_panel(ch, command, value.strip(), expected=expected)
        result = result or f"✅ {ch.mention} 역할 선택판에 반영했어요."
    await it.edit_original_response(content=result, allowed_mentions=discord.AllowedMentions.none())


@tree.error
async def command_error(it, error):
    import traceback
    traceback.print_exception(type(error), error, error.__traceback__)
    cause = getattr(error, "original", error)
    msg = "역할 설정 실패. Railway 로그에서 오류를 확인해주세요."
    if isinstance(cause, discord.HTTPException):
        msg = f"Discord 오류 {cause.code}. 봇의 채널 권한, 역할 관리 권한과 역할 순서를 확인해주세요."
    if it.response.is_done():
        await it.edit_original_response(content=msg)
    else:
        await it.response.send_message(msg, ephemeral=True)


@tree.command(name="역할설정", description="현재 채널 또는 지정한 채널에 게임 역할 선택판을 만들거나 갱신합니다.")
@discord.app_commands.default_permissions(manage_roles=True)
@discord.app_commands.describe(채널="생략하면 현재 채널에 게시합니다. 기존 역할 선택판이 있으면 갱신합니다.")
async def configure(it: discord.Interaction, 채널: discord.TextChannel = None):
    await execute(it, "/역할설정", channel=채널)


@tree.command(name="역할제목", description="이 채널의 역할 선택판 제목을 바꿉니다.")
@discord.app_commands.default_permissions(manage_roles=True)
@discord.app_commands.describe(제목="최대 120자")
async def title(it: discord.Interaction, 제목: str):
    await execute(it, "/역할제목", 제목)


@tree.command(name="역할문구", description="이 채널의 역할 선택판 본문을 바꿉니다.")
@discord.app_commands.default_permissions(manage_roles=True)
@discord.app_commands.describe(본문="최대 1500자. 줄바꿈은 역슬래시와 n을 붙여 입력하세요.")
async def body(it: discord.Interaction, 본문: str):
    await execute(it, "/역할문구", 본문.replace(r"\n", "\n"))


@tree.command(name="역할하단", description="이 채널의 역할 선택판 하단 안내를 수정하거나 지웁니다.")
@discord.app_commands.default_permissions(manage_roles=True)
@discord.app_commands.describe(안내="최대 250자. 지우려면 - 입력")
async def footer(it: discord.Interaction, 안내: str):
    await execute(it, "/역할하단", 안내)


class GameEditor(discord.ui.Modal, title="게임 버튼 편집"):
    def __init__(self, panel, defaults=False):
        super().__init__(timeout=600)
        self.snapshot = (panel.id, panel_buttons(panel))
        names = DEFAULT_LABELS if defaults else [label for label, _ in self.snapshot[1]]
        self.entries = discord.ui.TextInput(
            label="한 줄에 한 게임 · 최대 25개 (쉼표도 가능)",
            style=discord.TextStyle.paragraph, max_length=1500,
            default="\n".join(names))
        self.add_item(self.entries)

    async def on_submit(self, interaction):
        await execute(interaction, "/역할목록", self.entries.value, expected=self.snapshot)

    async def on_error(self, interaction, error):
        await command_error(interaction, error)


@tree.command(name="역할목록", description="현재 게임 목록을 편집창에서 수정합니다. 한 줄에 한 게임씩 입력하세요.")
@discord.app_commands.default_permissions(manage_roles=True, manage_guild=True)
@discord.app_commands.describe(기본값="켜면 기본 7개를 채워 엽니다. 제출 전에는 변경되지 않습니다.")
async def games(it: discord.Interaction, 기본값: bool = False):
    ch = it.channel
    perms = it.user.guild_permissions
    if not (own_guild(it.guild) and perms.manage_guild and perms.manage_roles):
        return await it.response.send_message("서버 관리와 역할 관리 권한이 필요합니다.", ephemeral=True)
    if not isinstance(ch, discord.TextChannel):
        return await it.response.send_message("선택판이 있는 텍스트 채널에서 실행해주세요.", ephemeral=True)
    missing = missing_permissions(ch)
    if missing:
        return await it.response.send_message("봇 권한 확인 — " + ", ".join(missing), ephemeral=True)
    try:
        old = await asyncio.wait_for(find_panel(ch), timeout=1.85)
    except asyncio.TimeoutError:
        return await it.response.send_message("선택판 조회가 지연됐어요. 잠시 후 다시 시도해주세요.", ephemeral=True)
    if not old:
        return await it.response.send_message("먼저 이 채널에서 /역할설정 을 실행해주세요.", ephemeral=True)
    await it.response.send_modal(GameEditor(old, 기본값))


async def restore_legacy(guild):
    # Only repair the old, single-SDVX panel. New edits always use v2 IDs.
    targets = [ch for ch in guild.text_channels
               if "".join(c for c in ch.name.lower() if c.isalnum()) in
               ("역할선택", "역할", "roles", "roleselect", "역할선택채널")]
    if len(targets) != 1:
        print("선택판 자동 복구 생략 — 역할 채널 식별 불가. /역할목록 기본값:True 사용")
        return
    ch = targets[0]
    if missing_permissions(ch):
        print("선택판 복구 권한 부족", missing_permissions(ch))
        return
    async with panel_lock:
        old = await find_panel(ch)
        if not old:
            return
        items = panel_buttons(old)
        if len(items) != 1 or normalize(items[0][0]) not in ("sdvx", "soundvoltex", "사볼"):
            return
        if old.components[0].children[0].custom_id != f"beatlab:game:custom:{items[0][1]}":
            return
        error = await publish_panel(ch, "/역할목록", ",".join(DEFAULT_LABELS),
                                    expected=(old.id, items))
        print(error or "SDVX 단일 선택판 복구 완료 (7개)")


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
    await register_commands(src.guild)
    try:
        await restore_legacy(src.guild)
    except discord.HTTPException as exc:
        print("기존 선택판 복구 실패", exc.status, exc.code)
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
