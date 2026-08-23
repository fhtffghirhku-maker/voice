import os
import sys
import asyncio

# ==========================================
# 🛠️ معالجة التوافقية مع Python 3.14 و discord.py
# ==========================================
if sys.version_info >= (3, 14):
    try:
        import discord
        if not hasattr(discord.Interaction, '__class_getitem__'):
            discord.Interaction.__class_getitem__ = classmethod(lambda cls, item: cls)
    except Exception:
        pass

import discord
from discord.ext import commands
from discord.ui import View, Select, Modal, TextInput, UserSelect, button, Button
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
MASTER_VOICE_ID = int(os.getenv("MASTER_VOICE_ID")) if os.getenv("MASTER_VOICE_ID") else None
CATEGORY_ID = int(os.getenv("CATEGORY_ID")) if os.getenv("CATEGORY_ID") else None

intents = discord.Intents.default()
intents.members = True
intents.voice_states = True
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)

temp_channels = {}
user_saved_names = {}

# --- النوافذ المنبثقة للقيم (Modals) ---

class TextModal(Modal):
    def __init__(self, title, label, callback_func):
        super().__init__(title=title)
        self.callback_func = callback_func
        self.input_field = TextInput(label=label, placeholder="أدخل القيمة هنا...")
        self.add_item(self.input_field)

    async def on_submit(self, interaction: discord.Interaction):
        await self.callback_func(interaction, self.input_field.value)

# --- أزرار موافقة/رفض رفع اليد للمالك ---

class RaiseHandDecisionView(View):
    def __init__(self, voice_channel, requester: discord.Member, owner_id: int):
        super().__init__(timeout=120)
        self.voice_channel = voice_channel
        self.requester = requester
        self.owner_id = owner_id

    @button(label="سماح ✅", style=discord.ButtonStyle.success)
    async def allow_btn(self, interaction: discord.Interaction, btn: Button):
        if interaction.user.id != self.owner_id:
            return await interaction.response.send_message("❌ فقط مالك الروم يمكنه اتخاذ القرار!", ephemeral=True)
        
        # إعطاء كافة صلاحيات التحدث والمشاركة
        await self.voice_channel.set_permissions(
            self.requester, 
            speak=True, 
            use_voice_activation=True, 
            connect=True, 
            view_channel=True,
            send_messages=True,
            read_message_history=True
        )
        if self.requester.voice and self.requester.voice.mute:
            try:
                await self.requester.edit(mute=False)
            except Exception:
                pass

        for item in self.children: item.disabled = True
        await interaction.response.edit_message(content=f"✅ سمح المالك {interaction.user.mention} لـ {self.requester.mention} بالتحدث والإنضمام.", view=self)

    @button(label="رفض ❌", style=discord.ButtonStyle.danger)
    async def deny_btn(self, interaction: discord.Interaction, btn: Button):
        if interaction.user.id != self.owner_id:
            return await interaction.response.send_message("❌ فقط مالك الروم يمكنه اتخاذ القرار!", ephemeral=True)
        
        for item in self.children: item.disabled = True
        await interaction.response.edit_message(content=f"❌ رفض المالك {interaction.user.mention} طلب {self.requester.mention}.", view=self)

# --- قائمة اختيار الأعضاء المتاحة للخيارات المتعددة ---

class MemberSelectView(View):
    def __init__(self, voice_channel, action_type, max_values=25):
        super().__init__(timeout=60)
        self.voice_channel = voice_channel
        self.action_type = action_type

        select = UserSelect(
            placeholder="👥 اختر عضواً أو أكثر للتطبيق عليهم...",
            min_values=1,
            max_values=min(max_values, 25)
        )
        select.callback = self.member_callback
        self.add_item(select)

    async def member_callback(self, interaction: discord.Interaction):
        selected_members = interaction.data.get("values", [])
        guild = interaction.guild
        members = [guild.get_member(int(m_id)) for m_id in selected_members if guild.get_member(int(m_id))]

        if not members:
            return await interaction.response.send_message("❌ لم يتم تحديد أعضاء صالحين.", ephemeral=True)

        success_list = []

        for m in members:
            if self.action_type == "allow_entry":
                await self.voice_channel.set_permissions(
                    m, 
                    connect=True, 
                    view_channel=True, 
                    speak=True, 
                    use_voice_activation=True,
                    send_messages=True,
                    read_message_history=True
                )
                success_list.append(m.mention)
            elif self.action_type == "kick":
                if m in self.voice_channel.members:
                    await m.move_to(None)
                    success_list.append(m.mention)
            elif self.action_type == "ban":
                await self.voice_channel.set_permissions(m, connect=False, view_channel=False)
                if m in self.voice_channel.members:
                    await m.move_to(None)
                success_list.append(m.mention)
            elif self.action_type == "unban":
                await self.voice_channel.set_permissions(m, overwrite=None)
                success_list.append(m.mention)
            elif self.action_type == "allow_speak":
                # السماح بالتحدث مع الإبقاء على إمكانية رؤية الشات وإرسال الرسائل
                await self.voice_channel.set_permissions(
                    m, 
                    speak=True, 
                    use_voice_activation=True, 
                    send_messages=True, 
                    read_message_history=True,
                    view_channel=True
                )
                if m.voice and m.voice.mute:
                    try: await m.edit(mute=False)
                    except Exception: pass
                success_list.append(m.mention)
            elif self.action_type == "deny_speak":
                # سحب صلاحية الصوت فقط مع ترك إمكانية رؤية القناة والشات للرغبة في رفع اليد
                await self.voice_channel.set_permissions(
                    m, 
                    speak=False, 
                    send_messages=True, 
                    read_message_history=True, 
                    view_channel=True, 
                    connect=True
                )
                if m.voice:
                    try: await m.edit(mute=True)
                    except Exception: pass
                success_list.append(m.mention)
            elif self.action_type == "transfer" and len(members) == 1:
                temp_channels[self.voice_channel.id] = m.id
                return await interaction.response.send_message(f"👑 تم نقل الملكية إلى: {m.mention}", ephemeral=True)

        if success_list:
            action_names = {
                "allow_entry": "إعطاء إذن دخول ورؤية خاص لـ",
                "kick": "طرد", "ban": "حظر", "unban": "إلغاء حظر",
                "allow_speak": "إعطاء التحدث ورفع الكتم لـ", "deny_speak": "كتم الصوت (مع ترك الشات مفتوح) لـ"
            }
            act_text = action_names.get(self.action_type, "تطبيق الإجراء على")
            await interaction.response.send_message(f"✅ تم {act_text}: {', '.join(success_list)}", ephemeral=True)
        else:
            await interaction.response.send_message("⚠️ لم يتم تطبيق الإجراء على أي عضو.", ephemeral=True)

# --- القائمة المنسدلة للأوامر المتقدمة ---

class VoiceControlSelect(Select):
    def __init__(self, voice_channel):
        self.voice_channel = voice_channel
        options = [
            discord.SelectOption(label="1. السماح لشخص بالدخول", value="allow_entry", emoji="🔑", description="إعطاء استثناء لشخص محدد للدخول والرؤية"),
            discord.SelectOption(label="2. تغيير اسم الروم", value="rename", emoji="✏️", description="تعديل اسم القناة وتذكر الاسم مستقبلاً"),
            discord.SelectOption(label="3. تحديد حد الأعضاء", value="limit", emoji="👥", description="تحديد عدد المتواجدين"),
            discord.SelectOption(label="4. كتم القناة بالكامل", value="mute_all", emoji="🔇", description="كتم صوت الجميع (مع إبقاء الشات)"),
            discord.SelectOption(label="5. إلغاء كتم القناة", value="unmute_all", emoji="🔊", description="إلغاء الكتم عن الجميع"),
            discord.SelectOption(label="6. حظر البث والكاميرا", value="toggle_stream", emoji="📹", description="منع/إتاحة مشاركة الشاشة الفيديو"),
            discord.SelectOption(label="7. نقل الملكية", value="transfer", emoji="👑", description="تحويل ملكية الروم لشخص آخر"),
            discord.SelectOption(label="8. طرد عضو من الروم", value="kick", emoji="🚫", description="طرد عضو أو أعضاء من الروم"),
            discord.SelectOption(label="9. حظر عضو من الروم", value="ban", emoji="🔨", description="منع أعضاء من الدخول"),
            discord.SelectOption(label="10. إلغاء حظر عضو", value="unban", emoji="🤝", description="السماح لأعضاء محظورين بالعودة"),
            discord.SelectOption(label="11. إعطاء صلاحية التحدث", value="allow_speak", emoji="🎙️", description="إلغاء كتم أعضاء محددين"),
            discord.SelectOption(label="12. سحب صلاحية التحدث", value="deny_speak", emoji="🤐", description="كتم صوت أعضاء محددين"),
            discord.SelectOption(label="13. تنبيه المتواجدين (Ping)", value="ping", emoji="🔔", description="إرسال تنبيه لكافة المتواجدين بالروم"),
            discord.SelectOption(label="14. تغيير معدل الصوت (Bitrate)", value="bitrate", emoji="📶", description="ضبط جودة الصوت"),
            discord.SelectOption(label="15. مطالبات المالك (Claim)", value="claim", emoji="⚡", description="استلام الملكية إذا خرج المالك"),
            discord.SelectOption(label="16. إنشاء رابط دعوة", value="invite", emoji="🔗", description="رابط للسيرفر/القناة"),
            discord.SelectOption(label="17. إعادة ضبط الصلاحيات", value="reset", emoji="🔄", description="إرجاع الإعدادات للوضع الافتراضي"),
            discord.SelectOption(label="18. حذف الروم", value="delete", emoji="🗑️", description="حذف القناة الصوتية فوراً")
        ]
        super().__init__(placeholder="⚙️ قائمة التحكم المتقدمة...", min_values=1, max_values=1, options=options)

    async def callback(self, interaction: discord.Interaction):
        owner_id = temp_channels.get(self.voice_channel.id)
        await interaction.message.edit(view=ChannelControlView(self.voice_channel))

        if self.values[0] == "claim":
            if interaction.user in self.voice_channel.members:
                temp_channels[self.voice_channel.id] = interaction.user.id
                return await interaction.response.send_message(f"👑 أصبحت الآن المالك الجديد للروم: {interaction.user.mention}", ephemeral=True)
            else:
                return await interaction.response.send_message("❌ يجب أن تكون داخل الروم الصوتي لاستلام الملكية!", ephemeral=True)

        if interaction.user.id != owner_id:
            return await interaction.response.send_message("❌ عذراً، فقط مالك الروم يمتلك صلاحية التحكم!", ephemeral=True)

        choice = self.values[0]
        guild = interaction.guild

        member_actions = ["allow_entry", "kick", "ban", "unban", "allow_speak", "deny_speak", "transfer"]
        if choice in member_actions:
            max_sel = 1 if choice == "transfer" else 25
            view = MemberSelectView(self.voice_channel, choice, max_values=max_sel)
            return await interaction.response.send_message("👇 **حدد العضو/الأعضاء من القائمة أدناه:**", view=view, ephemeral=True)

        if choice == "rename":
            async def _action(i, val):
                await self.voice_channel.edit(name=val)
                user_saved_names[i.user.id] = val
                await i.response.send_message(f"✅ تم تغيير الاسم وتحديث تفضيلك لـ: **{val}**", ephemeral=True)
            await interaction.response.send_modal(TextModal("تغيير اسم الروم", "الاسم الجديد", _action))

        elif choice == "limit":
            async def _action(i, val):
                if val.isdigit() and 0 <= int(val) <= 99:
                    await self.voice_channel.edit(user_limit=int(val))
                    await i.response.send_message(f"👥 تم تحديد حد الأعضاء: **{val}**", ephemeral=True)
                else:
                    await i.response.send_message("❌ أدخل رقماً بين 0 و 99.", ephemeral=True)
            await interaction.response.send_modal(TextModal("حد الأعضاء", "العدد (0 للمفتوح)", _action))

        elif choice == "mute_all":
            await self.voice_channel.set_permissions(guild.default_role, speak=False, send_messages=True, read_message_history=True)
            for m in self.voice_channel.members:
                if m.id != owner_id:
                    try: await m.edit(mute=True)
                    except Exception: pass
            await interaction.response.send_message("🔇 تم كتم صوت جميع المتواجدين (مع إبقاء الشات متاحاً لرؤية اللوحة).", ephemeral=True)

        elif choice == "unmute_all":
            await self.voice_channel.set_permissions(guild.default_role, speak=True, use_voice_activation=True, send_messages=True, read_message_history=True)
            for m in self.voice_channel.members:
                try: await m.edit(mute=False)
                except Exception: pass
            await interaction.response.send_message("🔊 تم السماح بالتحدث للجميع وإلغاء الكتم.", ephemeral=True)

        elif choice == "toggle_stream":
            current_perms = self.voice_channel.overwrites_for(guild.default_role)
            new_val = not current_perms.stream
            await self.voice_channel.set_permissions(guild.default_role, stream=new_val)
            status = "مسموح" if new_val else "ممنوع"
            await interaction.response.send_message(f"📹 تم تعديل صلاحية الفيديو والبث إلى: **{status}**", ephemeral=True)

        elif choice == "ping":
            mentions = " ".join([m.mention for m in self.voice_channel.members])
            await interaction.response.send_message(f"🔔 **تنبيه للمتواجدين:**\n{mentions}")

        elif choice == "bitrate":
            async def _action(i, val):
                if val.isdigit() and 8 <= int(val) <= 96:
                    await self.voice_channel.edit(bitrate=int(val) * 1000)
                    await i.response.send_message(f"📶 تم تغيير الجودة إلى: **{val} kbps**", ephemeral=True)
                else:
                    await i.response.send_message("❌ اختر قيمة بين 8 و 96.", ephemeral=True)
            await interaction.response.send_modal(TextModal("تعديل Bitrate", "القيمة بـ kbps (مثال: 64)", _action))

        elif choice == "invite":
            invite = await self.voice_channel.create_invite(max_age=86400, max_uses=0)
            await interaction.response.send_message(f"🔗 **رابط دعوة الروم:**\n{invite.url}", ephemeral=True)

        elif choice == "reset":
            await self.voice_channel.edit(name=f"🔊 | {interaction.user.display_name}", user_limit=0)
            await self.voice_channel.set_permissions(
                guild.default_role,
                connect=True,
                view_channel=True,
                speak=True,
                use_voice_activation=True,
                send_messages=True,
                read_message_history=True,
                attach_files=True,
                embed_links=True,
                use_external_emojis=True,
                use_external_stickers=True
            )
            for m in self.voice_channel.members:
                try: await m.edit(mute=False)
                except Exception: pass
            await interaction.response.send_message("🔄 تم إعادة ضبط إعدادات الروم للافتراضي.", ephemeral=True)

        elif choice == "delete":
            temp_channels.pop(self.voice_channel.id, None)
            await interaction.response.send_message("🗑️ جاري حذف الروم...", ephemeral=True)
            await self.voice_channel.delete()

# --- لوحة التحكم الشاملة ---

class ChannelControlView(View):
    def __init__(self, voice_channel):
        super().__init__(timeout=None)
        self.voice_channel = voice_channel
        self.add_item(VoiceControlSelect(voice_channel))

    async def _check_owner(self, interaction: discord.Interaction):
        owner_id = temp_channels.get(self.voice_channel.id)
        if interaction.user.id != owner_id:
            await interaction.response.send_message("❌ عذراً، فقط مالك الروم يمتلك صلاحية التحكم!", ephemeral=True)
            return False
        return True

    @button(label="قفل", style=discord.ButtonStyle.secondary, emoji="🔒", row=0)
    async def lock_btn(self, interaction: discord.Interaction, btn: Button):
        if not await self._check_owner(interaction): return
        # قفل الدخول الصوتي فقط، مع الإبقاء على إمكانية القراءة
        await self.voice_channel.set_permissions(interaction.guild.default_role, connect=False, read_message_history=True)
        await interaction.response.send_message("🔒 تم قفل الروم.", ephemeral=True)

    @button(label="فتح", style=discord.ButtonStyle.success, emoji="🔓", row=0)
    async def unlock_btn(self, interaction: discord.Interaction, btn: Button):
        if not await self._check_owner(interaction): return
        await self.voice_channel.set_permissions(interaction.guild.default_role, connect=True, read_message_history=True)
        await interaction.response.send_message("🔓 تم فتح الروم للجميع.", ephemeral=True)

    @button(label="إخفاء", style=discord.ButtonStyle.secondary, emoji="🕶️", row=0)
    async def hide_btn(self, interaction: discord.Interaction, btn: Button):
        if not await self._check_owner(interaction): return
        await self.voice_channel.set_permissions(interaction.guild.default_role, view_channel=False)
        await interaction.response.send_message("🕶️ تم إخفاء الروم عن باقي أعضاء السيرفر.", ephemeral=True)

    @button(label="إظهار", style=discord.ButtonStyle.success, emoji="👁️", row=0)
    async def show_btn(self, interaction: discord.Interaction, btn: Button):
        if not await self._check_owner(interaction): return
        await self.voice_channel.set_permissions(interaction.guild.default_role, view_channel=True, read_message_history=True)
        await interaction.response.send_message("👁️ تم إظهار الروم في القائمة.", ephemeral=True)

    @button(label="رفع اليد ✋", style=discord.ButtonStyle.primary, row=1)
    async def raise_hand_btn(self, interaction: discord.Interaction, btn: Button):
        owner_id = temp_channels.get(self.voice_channel.id)
        owner = interaction.guild.get_member(owner_id)

        if interaction.user.id == owner_id:
            return await interaction.response.send_message("❌ أنت مالك الروم بالفعل!", ephemeral=True)

        await interaction.response.send_message("✋ تم إرسال طلب لمالك الروم للسماح لك بالدخول/التحدث.", ephemeral=True)

        view = RaiseHandDecisionView(self.voice_channel, interaction.user, owner_id)
        owner_mention = owner.mention if owner else "مالك الروم"
        await self.voice_channel.send(
            content=f"✋ {owner_mention}، العضو {interaction.user.mention} يطلب الإذن بالدخول/التحدث في الروم!",
            view=view
        )

# --- الأحداث والتنفيذ التلقائي ---

@bot.event
async def on_ready():
    print(f"✅ تم تشغيل البوت بنجاح: {bot.user.name}")

@bot.event
async def on_voice_state_update(member, before, after):
    # عند دخول شخص لروم "اضغط لإنشاء روم"
    if after.channel and after.channel.id == MASTER_VOICE_ID:
        guild = member.guild
        category = guild.get_channel(CATEGORY_ID) if CATEGORY_ID else after.channel.category

        saved_name = user_saved_names.get(member.id)
        channel_name = saved_name if saved_name else f"🔊 | {member.display_name}"

        # صلاحيات القناة عند الإنشاء: تفعيل read_message_history بشكل صريح لـ @everyone
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(
                connect=True,
                view_channel=True,
                speak=True,
                use_voice_activation=True,
                send_messages=True,
                read_message_history=True,  # 👈 تسمح برؤية كافة الرسائل السابقة بالكامل
                attach_files=True,
                embed_links=True,
                use_external_emojis=True,
                use_external_stickers=True
            ),
            member: discord.PermissionOverwrite(
                connect=True,
                view_channel=True,
                speak=True,
                use_voice_activation=True,
                mute_members=True,
                send_messages=True,
                read_message_history=True,
                attach_files=True,
                embed_links=True,
                use_external_emojis=True,
                use_external_stickers=True
            )
        }

        voice_channel = await guild.create_voice_channel(
            name=channel_name,
            category=category,
            user_limit=0,
            overwrites=overwrites
        )

        await member.move_to(voice_channel)
        temp_channels[voice_channel.id] = member.id

        await asyncio.sleep(0.5)

        embed = discord.Embed(
            title="🎮 لوحة تحكم الروم الصوتي",
            description=(
                f"أهلاً بك {member.mention} في رومك الصوتي!\n\n"
                "**⚡ تحكم سريع:** استخدم الأزرار بالأسفل للقفل، الفتح، الإخفاء، والإظهار.\n"
                "**⚙️ تحكم متقدم:** اختر من القائمة المنسدلة للتحكم بالأعضاء والاستثناءات.\n"
                "**✋ رفع اليد:** يمكن لأي عضو مكتوم استخدام زر 'رفع اليد' لطلب التحدث."
            ),
            color=discord.Color.og_blurple()
        )

        try:
            await voice_channel.send(embed=embed, view=ChannelControlView(voice_channel))
        except Exception as e:
            print(f"❌ خطأ أثناء إرسال الرسالة في شات الفويس: {e}")

    # التعديل الهام: عند انضمام أي شخص لروم مؤقت موجود مسبقاً
    if after.channel and after.channel.id in temp_channels and after.channel != before.channel:
        # التأكد من إعطائه صلاحية قراءة الشات ورؤيته حتى لو كان مكتوماً أو الروم مقفل
        current_perms = after.channel.overwrites_for(member)
        if not current_perms.read_message_history or not current_perms.view_channel:
            await after.channel.set_permissions(
                member, 
                read_message_history=True, 
                view_channel=True, 
                send_messages=True
            )

    # حذف الروم عند خروج آخر شخص منه
    if before.channel and before.channel.id in temp_channels:
        v_channel = before.channel
        if len(v_channel.members) == 0:
            temp_channels.pop(v_channel.id, None)
            await v_channel.delete()

bot.run(BOT_TOKEN)