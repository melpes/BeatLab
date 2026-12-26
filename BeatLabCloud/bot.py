import asyncio
import os
import discord

intents = discord.Intents.none()
intents.guilds = True
intents.message_content = True
client = discord.Client(intents=intents, max_messages=None)
seen = set()
source_id = target_id = 0
failed = False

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
