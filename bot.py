import discord
from discord.ext import commands
import yt_dlp as youtube_dl
import asyncio
import datetime
from discord import ui, ButtonStyle
import math
import re
import os
from collections import deque

# Настройки бота
intents = discord.Intents.default()
intents.message_content = True
intents.voice_states = True

bot = commands.Bot(command_prefix='!', intents=intents, help_command=None)

# Очередь и активные плееры
queues = {}
now_playing = {}

# YT-DLP опции ТОЛЬКО для SoundCloud
ydl_opts = {
    'format': 'bestaudio/best',
    'extract_flat': False,
    'quiet': True,
    'no_warnings': True,
    'source_address': '0.0.0.0',
    'postprocessors': [],
}

ffmpeg_options = {
    'options': '-vn',
    'before_options': '-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5'
}

class MusicButtonView(ui.View):
    def __init__(self, guild_id):
        super().__init__(timeout=180)
        self.guild_id = guild_id
    
    @ui.button(style=ButtonStyle.green, emoji="▶️")
    async def resume_button(self, interaction: discord.Interaction, button: ui.Button):
        await self.resume_command(interaction)
    
    @ui.button(style=ButtonStyle.red, emoji="⏸️")
    async def pause_button(self, interaction: discord.Interaction, button: ui.Button):
        await self.pause_command(interaction)
    
    @ui.button(style=ButtonStyle.blurple, emoji="⏭️")
    async def skip_button(self, interaction: discord.Interaction, button: ui.Button):
        await self.skip_command(interaction)
    
    @ui.button(style=ButtonStyle.gray, emoji="⏹️")
    async def stop_button(self, interaction: discord.Interaction, button: ui.Button):
        await self.stop_command(interaction)
    
    async def resume_command(self, interaction: discord.Interaction):
        ctx = await bot.get_context(interaction.message)
        ctx.author = interaction.user
        await resume(ctx)
        await interaction.response.defer()
    
    async def pause_command(self, interaction: discord.Interaction):
        ctx = await bot.get_context(interaction.message)
        ctx.author = interaction.user
        await pause(ctx)
        await interaction.response.defer()
    
    async def skip_command(self, interaction: discord.Interaction):
        ctx = await bot.get_context(interaction.message)
        ctx.author = interaction.user
        await skip(ctx)
        await interaction.response.defer()
    
    async def stop_command(self, interaction: discord.Interaction):
        ctx = await bot.get_context(interaction.message)
        ctx.author = interaction.user
        await stop(ctx)
        await interaction.response.defer()

async def play_next(guild_id):
    if guild_id in queues and queues[guild_id]:
        # ИСПРАВЛЕНО: используем popleft() вместо pop(0)
        title, url, source, duration, requester, thumbnail = queues[guild_id].popleft()
        
        voice_client = discord.utils.get(bot.voice_clients, guild=bot.get_guild(guild_id))
        if voice_client and voice_client.is_connected():
            try:
                voice_client.play(
                    discord.FFmpegPCMAudio(source, **ffmpeg_options),
                    after=lambda e: asyncio.run_coroutine_threadsafe(play_next(guild_id), bot.loop)
                )
                voice_client.source = discord.PCMVolumeTransformer(voice_client.source)
                voice_client.source.volume = now_playing.get(guild_id, {}).get('volume', 0.5)
                
                now_playing[guild_id] = {
                    'title': title,
                    'url': url,
                    'requester': requester,
                    'start_time': datetime.datetime.now(),
                    'duration': duration,
                    'voice_channel': voice_client.channel.id,
                    'paused': False,
                    'thumbnail': thumbnail,
                    'volume': now_playing.get(guild_id, {}).get('volume', 0.5)
                }
                
                channel_id = now_playing[guild_id].get('text_channel')
                if channel_id:
                    channel = bot.get_channel(channel_id)
                    if channel:
                        embed = discord.Embed(
                            title="🎵 Сейчас играет",
                            description=f"**{title}**",
                            color=discord.Color.green(),
                            url=url
                        )
                        embed.add_field(name="Длительность", value=format_duration(duration))
                        embed.add_field(name="Добавил", value=requester.mention)
                        embed.set_footer(text="Используйте !help для списка команд")
                        
                        if thumbnail:
                            embed.set_thumbnail(url=thumbnail)
                        
                        view = MusicButtonView(guild_id)
                        await channel.send(embed=embed, view=view)
            except Exception as e:
                print(f"Ошибка воспроизведения: {e}")
                await play_next(guild_id)

def format_duration(seconds):
    if seconds == 0 or not seconds:
        return "Неизвестно"
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes}:{seconds:02d}"

@bot.event
async def on_ready():
    print(f'🎵 SoundCloud бот {bot.user.name} готов к работе!')
    print(f'ID бота: {bot.user.id}')
    await bot.change_presence(activity=discord.Activity(type=discord.ActivityType.listening, name="SoundCloud | !help"))

@bot.event
async def on_voice_state_update(member, before, after):
    if member.id == bot.user.id:
        return
    
    guild_id = member.guild.id
    voice_client = discord.utils.get(bot.voice_clients, guild=member.guild)
    
    if voice_client and voice_client.channel:
        if before.channel and before.channel == voice_client.channel:
            if len(voice_client.channel.members) == 1:
                try:
                    if guild_id in queues:
                        queues[guild_id].clear()
                    if guild_id in now_playing:
                        now_playing.pop(guild_id)
                    
                    await voice_client.disconnect()
                    
                    text_channel_id = now_playing.get(guild_id, {}).get('text_channel')
                    if text_channel_id:
                        channel = bot.get_channel(text_channel_id)
                        if channel:
                            embed = discord.Embed(
                                title="👋 Отключение",
                                description="Все участники вышли из голосового канала. Бот отключен.",
                                color=discord.Color.orange()
                            )
                            await channel.send(embed=embed)
                    
                    print(f"Бот отключился из {voice_client.channel.name} (пустой канал)")
                except Exception as e:
                    print(f"Ошибка отключения: {e}")

def is_soundcloud_url(url):
    soundcloud_domains = ['soundcloud.com', 'snd.sc', 'on.soundcloud.com']
    return any(domain in url.lower() for domain in soundcloud_domains)

async def search_soundcloud(query):
    if is_soundcloud_url(query):
        url = query
    else:
        url = f"scsearch:{query}"
    
    try:
        ydl_opts_search = ydl_opts.copy()
        ydl_opts_search['format'] = 'bestaudio'
        
        with youtube_dl.YoutubeDL(ydl_opts_search) as ydl:
            info = ydl.extract_info(url, download=False)
            
            if url.startswith('scsearch:'):
                if 'entries' in info and info['entries']:
                    return info['entries'][0]
                return None
            
            return info
    except Exception as e:
        print(f"Ошибка поиска: {e}")
        return None

@bot.command(name="play", aliases=["p"])
async def play(ctx, *, query: str):
    if not ctx.author.voice:
        embed = discord.Embed(
            title="❌ Ошибка",
            description="Сначала присоединитесь к голосовому каналу!",
            color=discord.Color.red()
        )
        await ctx.send(embed=embed)
        return
    
    voice_channel = ctx.author.voice.channel
    
    if not voice_channel.permissions_for(ctx.guild.me).connect:
        embed = discord.Embed(
            title="❌ Ошибка",
            description="У меня нет прав для подключения к этому каналу!",
            color=discord.Color.red()
        )
        await ctx.send(embed=embed)
        return
    
    if ctx.voice_client is None:
        await voice_channel.connect()
    elif ctx.voice_client.channel != voice_channel:
        await ctx.voice_client.move_to(voice_channel)
    
    search_embed = discord.Embed(
        title="🔎 Поиск на SoundCloud...",
        description=f"Ищу: `{query[:100]}`",
        color=discord.Color.blue()
    )
    search_msg = await ctx.send(embed=search_embed)
    
    try:
        info = await search_soundcloud(query)
        if not info:
            try:
                await search_msg.delete()
            except:
                pass
            embed = discord.Embed(
                title="❌ Ошибка",
                description="Не удалось найти трек на SoundCloud!",
                color=discord.Color.red()
            )
            await ctx.send(embed=embed)
            return
        
        title = info.get('title', 'Неизвестный трек')
        url = info.get('webpage_url') or info.get('url')
        duration = info.get('duration', 0)
        thumbnail = info.get('thumbnail')
        
        if not url or 'soundcloud.com' not in url:
            try:
                await search_msg.delete()
            except:
                pass
            embed = discord.Embed(
                title="❌ Ошибка",
                description="Найденный контент не является треком SoundCloud!",
                color=discord.Color.red()
            )
            await ctx.send(embed=embed)
            return
        
        ydl_opts_audio = ydl_opts.copy()
        ydl_opts_audio['format'] = 'bestaudio[ext=webm]/bestaudio/best'
        
        with youtube_dl.YoutubeDL(ydl_opts_audio) as ydl:
            audio_info = ydl.extract_info(url, download=False)
            if 'url' in audio_info:
                audio_url = audio_info['url']
            elif 'formats' in audio_info:
                for fmt in audio_info['formats']:
                    if fmt.get('acodec') != 'none' and fmt.get('vcodec') == 'none':
                        audio_url = fmt['url']
                        break
                else:
                    audio_url = audio_info['formats'][0]['url']
            else:
                try:
                    await search_msg.delete()
                except:
                    pass
                embed = discord.Embed(
                    title="❌ Ошибка",
                    description="Не удалось получить аудио URL!",
                    color=discord.Color.red()
                )
                await ctx.send(embed=embed)
                return
        
        try:
            await search_msg.delete()
        except:
            pass
        
        guild_id = ctx.guild.id
        if guild_id not in queues:
            queues[guild_id] = deque()
        
        queues[guild_id].append((title, url, audio_url, duration, ctx.author, thumbnail))
        
        if guild_id not in now_playing:
            now_playing[guild_id] = {'text_channel': ctx.channel.id}
        else:
            now_playing[guild_id]['text_channel'] = ctx.channel.id
        
        if not ctx.voice_client.is_playing() and not now_playing.get(guild_id, {}).get('paused', False):
            await play_next(guild_id)
        else:
            embed = discord.Embed(
                title="✅ Добавлено в очередь",
                description=f"**{title}**",
                color=discord.Color.green(),
                url=url
            )
            embed.add_field(name="Позиция", value=f"#{len(queues[guild_id])}")
            embed.add_field(name="Длительность", value=format_duration(duration))
            embed.set_footer(text=f"Добавил: {ctx.author.display_name}")
            
            if thumbnail:
                embed.set_thumbnail(url=thumbnail)
            
            await ctx.send(embed=embed)
    
    except Exception as e:
        try:
            await search_msg.delete()
        except:
            pass
        embed = discord.Embed(
            title="❌ Ошибка",
            description=f"Произошла ошибка:\n```{str(e)[:200]}```",
            color=discord.Color.red()
        )
        await ctx.send(embed=embed)

@bot.command(name="skip", aliases=["s"])
async def skip(ctx):
    if not ctx.voice_client or not ctx.voice_client.is_connected():
        embed = discord.Embed(
            title="❌ Ошибка",
            description="Бот не подключен к голосовому каналу!",
            color=discord.Color.red()
        )
        await ctx.send(embed=embed)
        return
    
    guild_id = ctx.guild.id
    
    if ctx.voice_client.is_playing():
        ctx.voice_client.stop()
        embed = discord.Embed(
            title="⏭️ Трек пропущен",
            color=discord.Color.blue()
        )
        await ctx.send(embed=embed)
    elif guild_id in now_playing and now_playing[guild_id].get('paused'):
        await play_next(guild_id)
    else:
        embed = discord.Embed(
            title="ℹ️ Информация",
            description="Нет активного трека для пропуска",
            color=discord.Color.blue()
        )
        await ctx.send(embed=embed)

@bot.command(name="stop")
async def stop(ctx):
    if not ctx.voice_client or not ctx.voice_client.is_connected():
        embed = discord.Embed(
            title="❌ Ошибка",
            description="Бот не подключен к голосовому каналу!",
            color=discord.Color.red()
        )
        await ctx.send(embed=embed)
        return
    
    guild_id = ctx.guild.id
    if guild_id in queues:
        queues[guild_id].clear()
    if guild_id in now_playing:
        now_playing.pop(guild_id)
    
    await ctx.voice_client.disconnect()
    
    embed = discord.Embed(
        title="⏹️ Воспроизведение остановлено",
        description="Очередь очищена, бот отключен",
        color=discord.Color.red()
    )
    await ctx.send(embed=embed)

@bot.command(name="pause")
async def pause(ctx):
    if not ctx.voice_client or not ctx.voice_client.is_connected():
        embed = discord.Embed(
            title="❌ Ошибка",
            description="Бот не подключен к голосовому каналу!",
            color=discord.Color.red()
        )
        await ctx.send(embed=embed)
        return
    
    if ctx.voice_client.is_playing():
        ctx.voice_client.pause()
        guild_id = ctx.guild.id
        if guild_id in now_playing:
            now_playing[guild_id]['paused'] = True
            now_playing[guild_id]['paused_at'] = (datetime.datetime.now() - now_playing[guild_id]['start_time']).total_seconds()
        
        embed = discord.Embed(
            title="⏸️ Воспроизведение приостановлено",
            color=discord.Color.orange()
        )
        await ctx.send(embed=embed)
    else:
        embed = discord.Embed(
            title="ℹ️ Информация",
            description="Воспроизведение уже приостановлено",
            color=discord.Color.blue()
        )
        await ctx.send(embed=embed)

@bot.command(name="resume", aliases=["r"])
async def resume(ctx):
    if not ctx.voice_client or not ctx.voice_client.is_connected():
        embed = discord.Embed(
            title="❌ Ошибка",
            description="Бот не подключен к голосовому каналу!",
            color=discord.Color.red()
        )
        await ctx.send(embed=embed)
        return
    
    guild_id = ctx.guild.id
    
    if ctx.voice_client.is_paused():
        ctx.voice_client.resume()
        if guild_id in now_playing:
            now_playing[guild_id]['paused'] = False
            if 'paused_at' in now_playing[guild_id]:
                paused_time = now_playing[guild_id]['paused_at']
                now_playing[guild_id]['start_time'] = datetime.datetime.now() - datetime.timedelta(seconds=paused_time)
                del now_playing[guild_id]['paused_at']
        
        embed = discord.Embed(
            title="▶️ Воспроизведение возобновлено",
            color=discord.Color.green()
        )
        await ctx.send(embed=embed)
    elif not ctx.voice_client.is_playing() and guild_id in queues and queues[guild_id]:
        await play_next(guild_id)
    else:
        embed = discord.Embed(
            title="ℹ️ Информация",
            description="Нет приостановленного трека",
            color=discord.Color.blue()
        )
        await ctx.send(embed=embed)

@bot.command(name="volume", aliases=["vol", "v"])
async def volume(ctx, level: int = None):
    if not ctx.voice_client or not ctx.voice_client.is_connected():
        embed = discord.Embed(
            title="❌ Ошибка",
            description="Бот не подключен к голосовому каналу!",
            color=discord.Color.red()
        )
        await ctx.send(embed=embed)
        return
    
    if level is None:
        guild_id = ctx.guild.id
        current_vol = now_playing.get(guild_id, {}).get('volume', 0.5) * 100
        embed = discord.Embed(
            title="🔊 Текущая громкость",
            description=f"**{int(current_vol)}%**",
            color=discord.Color.blue()
        )
        await ctx.send(embed=embed)
        return
    
    if level < 1 or level > 150:
        embed = discord.Embed(
            title="❌ Ошибка",
            description="Уровень громкости должен быть от 1 до 150!",
            color=discord.Color.red()
        )
        await ctx.send(embed=embed)
        return
    
    volume_level = level / 100.0
    
    if ctx.voice_client.source:
        ctx.voice_client.source.volume = volume_level
    
    guild_id = ctx.guild.id
    if guild_id not in now_playing:
        now_playing[guild_id] = {}
    now_playing[guild_id]['volume'] = volume_level
    
    embed = discord.Embed(
        title="🔊 Громкость изменена",
        description=f"Установлена на **{level}%**",
        color=discord.Color.green()
    )
    await ctx.send(embed=embed)

@bot.command(name="seek")
async def seek(ctx, time_str: str):
    if not ctx.voice_client or not ctx.voice_client.is_connected() or not ctx.voice_client.is_playing():
        embed = discord.Embed(
            title="❌ Ошибка",
            description="Нет активного воспроизведения!",
            color=discord.Color.red()
        )
        await ctx.send(embed=embed)
        return
    
    try:
        if ':' in time_str:
            parts = list(map(int, time_str.split(':')))
            if len(parts) == 2:
                minutes, seconds = parts
                target_time = minutes * 60 + seconds
            elif len(parts) == 3:
                hours, minutes, seconds = parts
                target_time = hours * 3600 + minutes * 60 + seconds
            else:
                raise ValueError
        else:
            target_time = int(time_str)
    except:
        embed = discord.Embed(
            title="❌ Ошибка",
            description="Неверный формат времени! Используйте: MM:SS или секунды",
            color=discord.Color.red()
        )
        await ctx.send(embed=embed)
        return
    
    guild_id = ctx.guild.id
    if guild_id in now_playing:
        current = now_playing[guild_id]
        if target_time < current['duration']:
            ctx.voice_client.stop()
            current['start_time'] = datetime.datetime.now() - datetime.timedelta(seconds=target_time)
            
            embed = discord.Embed(
                title="⏩ Перемотка",
                description=f"Перемотано на {format_duration(target_time)}",
                color=discord.Color.green()
            )
            await ctx.send(embed=embed)
        else:
            embed = discord.Embed(
                title="❌ Ошибка",
                description="Время перемотки превышает длительность трека!",
                color=discord.Color.red()
            )
            await ctx.send(embed=embed)
    else:
        embed = discord.Embed(
            title="❌ Ошибка",
            description="Нет информации о текущем треке!",
            color=discord.Color.red()
        )
        await ctx.send(embed=embed)

@bot.command(name="queue", aliases=["q"])
async def queue_list(ctx):
    guild_id = ctx.guild.id
    if guild_id not in queues or not queues[guild_id]:
        embed = discord.Embed(
            title="📋 Очередь воспроизведения",
            description="Очередь пуста!",
            color=discord.Color.blue()
        )
        await ctx.send(embed=embed)
        return
    
    queue_list = list(queues[guild_id])
    current = now_playing.get(guild_id, {})
    
    embed = discord.Embed(
        title="📋 Очередь SoundCloud",
        color=discord.Color.purple()
    )
    
    if current:
        progress = ""
        if 'start_time' in current and 'duration' in current:
            elapsed = (datetime.datetime.now() - current['start_time']).total_seconds()
            if current.get('paused'):
                elapsed = current.get('paused_at', elapsed)
            progress = f"\n⏱️ {format_duration(int(elapsed))}/{format_duration(current['duration'])}"
        
        embed.add_field(
            name="🎵 Сейчас играет",
            value=f"**{current.get('title', 'Неизвестно')}**{progress}\n👤 {current.get('requester', 'Неизвестно')}",
            inline=False
        )
    
    if queue_list:
        queue_text = ""
        for i, (title, url, _, duration, requester, _) in enumerate(queue_list[:10], 1):
            dur_text = format_duration(duration)
            queue_text += f"**{i}. {title[:50]}**\n"
            queue_text += f"   ⏱️ {dur_text} | 👤 {requester.display_name}\n"
        
        if len(queue_list) > 10:
            queue_text += f"\n...и еще {len(queue_list) - 10} треков"
        
        embed.add_field(name="Очередь", value=queue_text[:1024], inline=False)
    
    await ctx.send(embed=embed)

@bot.command(name="nowplaying", aliases=["np", "current"])
async def now_playing_cmd(ctx):
    guild_id = ctx.guild.id
    if guild_id not in now_playing:
        embed = discord.Embed(
            title="ℹ️ Информация",
            description="Сейчас ничего не играет!",
            color=discord.Color.blue()
        )
        await ctx.send(embed=embed)
        return
    
    current = now_playing[guild_id]
    
    if 'start_time' in current and 'duration' in current and current['duration'] > 0:
        elapsed = (datetime.datetime.now() - current['start_time']).total_seconds()
        if current.get('paused'):
            elapsed = current.get('paused_at', elapsed)
        
        progress = min(elapsed / current['duration'], 1)
        progress_bar_length = 15
        filled = int(progress_bar_length * progress)
        progress_bar = "▬" * filled + "🔘" + "▬" * (progress_bar_length - filled - 1)
        
        progress_text = f"{format_duration(int(elapsed))} / {format_duration(current['duration'])}"
    else:
        progress_bar = "▬" * 15
        progress_text = "Неизвестно"
    
    embed = discord.Embed(
        title="🎵 Сейчас играет (SoundCloud)",
        description=f"**{current.get('title', 'Неизвестно')}**",
        color=discord.Color.green(),
        url=current.get('url', '')
    )
    
    embed.add_field(name="Прогресс", value=progress_text, inline=False)
    embed.add_field(name="", value=progress_bar, inline=False)
    embed.add_field(name="Громкость", value=f"{int((current.get('volume', 0.5) * 100))}%", inline=True)
    embed.add_field(name="Добавил", value=current.get('requester', 'Неизвестно'), inline=True)
    
    if current.get('thumbnail'):
        embed.set_thumbnail(url=current['thumbnail'])
    
    await ctx.send(embed=embed)

@bot.command(name="help", aliases=["h", "commands"])
async def help_command(ctx):
    embed = discord.Embed(
        title="🎵 SoundCloud Музыкальный Бот - Помощь",
        description="Все команды начинаются с `!`\nБот работает только с SoundCloud",
        color=discord.Color.blue()
    )
    
    commands_list = [
        ("`!play <название/ссылка>`", "Найти и воспроизвести трек с SoundCloud"),
        ("`!pause`", "Приостановить воспроизведение"),
        ("`!resume` / `!r`", "Возобновить воспроизведение"),
        ("`!skip` / `!s`", "Пропустить текущий трек"),
        ("`!stop`", "Остановить воспроизведение и отключиться"),
        ("`!volume <1-150>`", "Установить громкость (по умолчанию 50%)"),
        ("`!seek <MM:SS>`", "Перемотать трек на указанное время"),
        ("`!queue` / `!q`", "Показать очередь воспроизведения"),
        ("`!nowplaying` / `!np`", "Показать информацию о текущем треке"),
        ("`!help`", "Показать это сообщение"),
        ("`!clear`", "Очистить очередь")
    ]
    
    for cmd, desc in commands_list:
        embed.add_field(name=cmd, value=desc, inline=False)
    
    embed.set_footer(text="Бот автоматически отключится, если все выйдут из голосового канала")
    await ctx.send(embed=embed)

@bot.command(name="clear")
async def clear_queue(ctx):
    guild_id = ctx.guild.id
    if guild_id in queues:
        queues[guild_id].clear()
        embed = discord.Embed(
            title="🗑️ Очередь очищена",
            color=discord.Color.green()
        )
    else:
        embed = discord.Embed(
            title="ℹ️ Информация",
            description="Очередь уже пуста",
            color=discord.Color.blue()
        )
    await ctx.send(embed=embed)

# Запуск бота
TOKEN = "токен"

if __name__ == "__main__":
    print("Запуск SoundCloud музыкального бота...")
    bot.run(TOKEN)