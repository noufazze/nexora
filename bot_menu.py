"""Transport-independent reply-keyboard menu for Nexora's local laboratory."""
from dataclasses import dataclass,field
BACK="⬅ Назад"
CANCEL="✖ Отменить"
HOME="🏠 Главное меню"
CONNECT="🔗 Привязать аккаунт"
SERVERS="🎮 Мои серверы"
PLANS="📦 Тарифы"
PROFILE="👤 Профиль"
SUPPORT="💬 Поддержка"
NEXT="Следующая →"
PREV="← Предыдущая"
PANEL="🌐 Панель сервера"
COMMAND="⌨ Команда в консоль"
FILES="📁 Файлы"
ACCEPT_EULA="✓ Принимаю EULA и запускаю"
EULA_URL="https://www.minecraft.net/en-us/eula"
POWER={"▶ Запуск":"start","⏹ Стоп":"stop","🔄 Рестарт":"restart"}
STATUS={"install_failed":"🔴 Ошибка установки","unavailable":"🟠 API недоступен","suspended":"⚫ Приостановлен","installing":"🟡 Устанавливается","unknown":"⚪ Неизвестно","starting":"🟡 Запускается","stopping":"🟡 Останавливается","restarting":"🟡 Перезапускается","external":"🟠 Порт занят внешним процессом","online":"🟢 В сети","offline":"⚫ Остановлен","expired":"🟠 Срок истёк"}
SITE="http://127.0.0.1:8000/"
@dataclass
class Screen:
    text:str
    rows:list
    app_path:str=""
@dataclass
class State:
    page:str="home"
    selected:str=""
    choices:dict=field(default_factory=dict)
    offset:int=0
    plan:dict=field(default_factory=dict)
    subject:str=""
    order:str=""
    ticket:str=""
    code:str=""
class Menu:
    def __init__(self,api,issue,revoke,username="",site=SITE):
        self.api=api;self.issue=issue;self.revoke=revoke;self.username=username
        self.states={};self.site=site
    def state(self,tg): return self.states.setdefault(tg,State())
    async def call(self,tg,path,method="GET",data=None):return await self.api(tg,path,method,data)
    async def home(self,tg,notice=""):
        st=self.state(tg)
        if st.page=="connect":await self.revoke(tg)
        self.states[tg]=State()
        u=await self.call(tg,"/auth/me")
        rows=[[SERVERS,PLANS],[PROFILE,SUPPORT]]
        if not u:rows.insert(0,[CONNECT])
        return Screen((notice+"\n\n" if notice else "")+"🎮 NEXORA HOST\n━━━━━━━━━━━━━━\n"+("Аккаунт подключён. Управляйте серверами прямо здесь." if u else "Привяжите аккаунт, чтобы открыть управление.")+"\nПлатежи отключены.",rows)
    async def connect(self,tg,login=False):
        u=await self.call(tg,"/auth/me")
        if u and not login:return await self.home(tg,"Telegram уже привязан.")
        code=await self.issue(tg,"login" if login else "connect")
        self.states[tg]=State(page="connect",code=code)
        return Screen(f"🔐 Подключение Nexora\n━━━━━━━━━━━━━━\nTelegram ID: {tg}\nКод: {code}\n\nНа сайте откройте «Аккаунт» для привязки или «Telegram» на странице входа. Введите ID и код. Код действует 5 минут. Никому не сообщайте его.",[[CANCEL]])
    def list_screen(self,st,items,label,key,title):
        start=st.offset
        st.choices={}
        rows=[]
        for i,r in enumerate(items[start:start+8],start+1):
            name=label(r).replace("\n"," ")[:45]
            button=name if name not in st.choices else f"{name} · {i}"
            while button in st.choices:button+="·"
            st.choices[button]=r[key]
            rows.append([button])
        pager=[]
        if start:pager.append(PREV)
        if start+8<len(items):pager.append(NEXT)
        if pager:rows.append(pager)
        rows.append([HOME])
        return Screen(title+(f"\nВсего: {len(items)}" if items else "\nПока пусто."),rows)
    async def servers(self,tg,reset=False):
        st=self.state(tg)
        if reset:st.offset=0
        rows=await self.call(tg,"/servers")
        if rows is None:return await self.connect(tg)
        st.page="servers";st.offset=min(st.offset,max(0,(len(rows)-1)//8*8))
        return self.list_screen(st,rows,lambda s:"🎮 "+s["name"],"id","🎮 Мои серверы\n━━━━━━━━━━━━━━\nВыберите сервер:")
    async def server(self,tg,notice=""):
        st=self.state(tg)
        s=await self.call(tg,"/servers/"+st.selected)
        if not s:return await self.home(tg,"Сервер недоступен.")
        st.page="server";m=s["metrics"];p=s["plan"]
        if not s.get("simulation",True):
            val=lambda key: str(m[key]) if m.get(key) is not None else "—"
            text=(notice+"\n\n" if notice else "")+f"🎮 {s['name']} ({'Nexora' if s.get('provider')=='pterodactyl' else 'локальный'})\n━━━━━━━━━━━━━━\n{STATUS.get(s['state'],s['state'])}\nВерсия: {s['version']}\nАдрес: {s['address']}\nИгроки: {val('players')}/{val('max_players')}\nCPU: {val('cpu')} %\nRAM процесса: {val('ram_gb')} ГБ\nУправление через Nexora."
            return Screen(text,[["▶ Запуск","⏹ Стоп"],["🔄 Рестарт","🖥 Консоль"],[FILES,COMMAND],[PANEL,"🔄 Обновить"],[BACK,HOME]], "#server="+st.selected)
        text=(notice+"\n\n" if notice else "")+f"🎮 {s['name']}\n━━━━━━━━━━━━━━\n{STATUS.get(s['state'],s['state'])}\nВерсия: {s['version']}\nВиртуальный адрес: {s['address']}\nИгроки: {m.get('players',0)}/{m.get('max_players',20)}\nCPU: {m['cpu']}%\nRAM: {m['ram_gb']} / {p['ram']} ГБ\nДиск: {m['disk_gb']} / {p['disk']} ГБ\nАренда до: {s['expires_at'][:10]}\nПоказатели виртуальные."
        rows=[["▶ Запуск","⏹ Стоп"],["🔄 Рестарт","🖥 Консоль"],[FILES,COMMAND],[PANEL,"📅 Продлить (тест)"],[BACK,HOME]]
        return Screen(text,rows,"#server="+st.selected)
    async def plans(self,tg):
        st=self.state(tg);st.page="plans";st.choices={}
        r=await self.call(tg,"/catalog")
        rows=[]
        capacity=await self.call(tg,"/capacity") if await self.call(tg,"/auth/me") else None
        for p in r["plans"]:
            label=f"{p['name']} · {p['price']} ₽/мес."
            if capacity and not capacity["plans"].get(p["id"]):
                rows.append([label+" · нет ресурсов"])
            else:st.choices[label]=p;rows.append([label])
        return Screen("📦 Тарифы Minecraft\n━━━━━━━━━━━━━━\nВыберите подходящий тариф. Платежи отключены.",rows+[[HOME]])
    async def checkout(self,tg):
        st=self.state(tg)
        o=await self.call(tg,"/orders/"+st.order)
        if o["status"]=="simulated":
            servers=await self.call(tg,"/servers")
            match=next((s for s in servers if s["order_id"]==o["id"]),None)
            if match:
                st.selected=match["id"];return await self.server(tg,"✅ Заказ подтверждён на сайте")
        if o["status"]=="cancelled":return await self.home(tg,"Заказ отменён.")
        st.page="checkout"
        promo=f"\nПромокод: {o['promo']}" if o["promo"] else ""
        return Screen(f"🧾 Заказ оформляется на сайте\n{o['name']}\nСумма: {o['price']} ₽{promo}\n\nОткройте на ПК:\n{self.site}#checkout={o['id']}\n\nНа странице оплаты можно проверить промокод и подтвердить заказ.\nЕсли Mini App ещё не настроено, локальная ссылка откроется только на ПК.",[["🔄 Проверить статус"],["Отменить заказ"],[HOME]],"#checkout="+o["id"])
    async def profile(self,tg):
        u=await self.call(tg,"/auth/me")
        if not u:return await self.connect(tg)
        stats=await self.call(tg,"/stats")
        self.state(tg).page="profile"
        return Screen(f"👤 Профиль\n━━━━━━━━━━━━━━\nЛичный номер (Telegram ID): {tg}\nEmail: {u['email'] or 'не указан'}\nСерверы: {stats['servers']}\nВ сети: {stats['online']}\nСумма заказов: {stats['simulated_total']} ₽\nАккаунт связан ✅",[["🔗 Реферальная ссылка"],[HOME]])
    async def support(self,tg,reset=False):
        st=self.state(tg)
        if reset:st.offset=0
        rows=await self.call(tg,"/tickets")
        if rows is None:return await self.connect(tg)
        st.page="support";st.offset=min(st.offset,max(0,(len(rows)-1)//8*8))
        sc=self.list_screen(st,rows,lambda t:("🟢 " if t["status"]=="open" else "⚫ ")+t["subject"],"id","💬 Поддержка\n━━━━━━━━━━━━━━\nВаши обращения:")
        sc.rows.insert(0,["✉ Новое обращение"]);return sc
    async def ticket_view(self,tg):
        st=self.state(tg)
        t=await self.call(tg,"/tickets/"+st.ticket)
        st.page="ticket"
        replies="\n\n".join(("Поддержка" if r["role"]=="admin" else "Клиент")+": "+r["body"] for r in t["replies"])[-3000:]
        return Screen(f"💬 {t['subject']}\nСтатус: {t['status']}\n\n{replies}",([["✍ Ответить","✓ Закрыть"]] if t["status"]=="open" else [])+[[BACK,HOME]])
    async def handle(self,tg,text):
        text=text.strip();st=self.state(tg)
        if text.startswith("/start") or text==HOME:return await self.home(tg)
        if text=="/login":return await self.connect(tg,True)
        if text==CONNECT:return await self.connect(tg)
        if st.page=="connect":
            if text==CANCEL:return await self.home(tg,"Запрос отменён.")
            u=await self.call(tg,"/auth/me")
            if u:return await self.home(tg,"Аккаунт подключён.")
            return Screen("Введите ID и код на сайте. Для отмены нажмите кнопку ниже.",[[CANCEL]])
        if text==SERVERS:return await self.servers(tg,True)
        if text==PLANS:return await self.plans(tg)
        if text==PROFILE:return await self.profile(tg)
        if text==SUPPORT:return await self.support(tg,True)
        if text in (BACK,CANCEL):
            if st.page in ("server",):return await self.servers(tg,True)
            if st.page in ("console","command","files","renew","panel","eula"):return await self.server(tg)
            if st.page in ("plan","name","version","checkout"):return await self.plans(tg)
            if st.page in ("ticket","subject","body","reply"):return await self.support(tg,True)
            if st.page=="referral":return await self.profile(tg)
            return await self.home(tg)
        if st.page in ("servers","support") and text in (NEXT,PREV):
            st.offset=max(0,st.offset+(8 if text==NEXT else -8))
            return await (self.servers(tg) if st.page=="servers" else self.support(tg))
        if st.page=="servers" and text in st.choices:
            st.selected=st.choices[text];return await self.server(tg)
        if st.page=="eula":
            if text!=ACCEPT_EULA:return Screen("Ознакомьтесь с "+EULA_URL+" и подтвердите согласие либо отмените.",[[ACCEPT_EULA],[CANCEL]])
            r=await self.call(tg,"/servers/"+st.selected+"/eula","POST")
            if not r or not r.get("saved"):
                return Screen("Не удалось подтвердить согласие. Попробуйте снова.",[[ACCEPT_EULA],[CANCEL]])
            return await self.server(tg,"✅ EULA принята. Запуск запрошен, если сервер был выключен.")
        if st.page=="server":
            if text in POWER:
                r=await self.call(tg,"/servers/"+st.selected+"/power","POST",{"action":POWER[text]})
                if r.get("eula_required"):
                    st.page="eula"
                    return Screen("Для первого запуска ознакомьтесь с Minecraft EULA:\n"+EULA_URL+"\n\nПодтвердите согласие, чтобы продолжить. Без согласия сервер не запускается.",[[ACCEPT_EULA],[CANCEL]])
                if r.get("installation_pending"):
                    return await self.server(tg,"⏳ Дождитесь завершения установки или текущей операции.")
                return await self.server(tg,"✅ Запрос принят" if not r.get("simulation",True) else "✅ Виртуальное действие выполнено")
            if text=="🔄 Обновить":return await self.server(tg)
            if text==PANEL:
                st.page="panel";return Screen("🌐 Панель сервера:\n"+self.site+"#server="+st.selected,[[BACK,HOME]],"#server="+st.selected)
            if text==FILES:
                files=await self.call(tg,"/servers/"+st.selected+"/files")
                st.page="files"
                return Screen("📁 Файлы сервера\n"+"\n".join(f["name"] for f in files)+"\n\nОткрыть на сайте: "+self.site+"#server="+st.selected+"&tab=files",[[BACK,HOME]],"#server="+st.selected+"&tab=files")
            if text=="🖥 Консоль":
                logs=await self.call(tg,"/servers/"+st.selected+"/console");st.page="console"
                return Screen("🖥 Последние события\n"+"\n".join(r["message"] for r in logs)[-3000:],[[COMMAND],[BACK,HOME]])
            if text=="📅 Продлить (тест)":
                st.page="renew";return Screen("Продлить аренду на 30 дней? Без списаний.",[["✓ Подтвердить продление"],[CANCEL]])
        if st.page in ("server","console") and text==COMMAND:
            st.page="command";return Screen("⌨ Введите команду (например list). На локальном сервере команда выполняется в игре; на виртуальном сервере — имитируется.",[[CANCEL]])
        if st.page=="command":
            if not text or len(text)>300:return Screen("Команда должна содержать 1–300 символов.",[[CANCEL]])
            r=await self.call(tg,"/servers/"+st.selected+"/console","POST",{"command":text})
            return await self.server(tg,r["message"])
        if st.page=="renew" and text=="✓ Подтвердить продление":
            from uuid import uuid4
            await self.call(tg,"/servers/"+st.selected+"/renew","POST",{"request_id":uuid4().hex});return await self.server(tg,"✅ Продление на 30 дней без списаний")
        if st.page=="plans" and text in st.choices:
            p=st.choices[text];st.plan=p;st.page="plan"
            return Screen(f"📦 {p['name']}\n━━━━━━━━━━━━━━\nRAM: {p['ram']} ГБ\nCPU: {p['cpu']} vCPU\nДиск: {p['disk']} ГБ\nЦена: {p['price']} ₽ / 30 дней\n\nПромокоды и подтверждение заказа — только на сайте. Реальные платежи отключены.",[["Создать заказ"],[BACK,HOME]])
        if st.page=="plan" and text=="Создать заказ":
            if not await self.call(tg,"/auth/me"):return await self.connect(tg)
            st.page="name";return Screen("Введите название сервера (до 40 символов).",[[CANCEL]])
        if st.page=="name":
            if not 1<=len(text)<=40:return Screen("Введите имя от 1 до 40 символов.",[[CANCEL]])
            st.subject=text;r=await self.call(tg,"/catalog");st.choices={v:v for v in r["versions"]};st.page="version"
            return Screen("Выберите версию Minecraft:",[[v] for v in st.choices]+[[CANCEL]])
        if st.page=="version" and text in st.choices:
            r=await self.call(tg,"/orders","POST",{"plan_id":st.plan["id"],"name":st.subject,"version":text})
            st.order=r["id"];st.page="checkout"
            return await self.checkout(tg)
        if st.page=="checkout":
            if text=="Отменить заказ":
                await self.call(tg,"/orders/"+st.order+"/cancel","POST");return await self.home(tg,"Заказ отменён.")
            if text in ("🔄 Проверить статус","Подтвердить заказ"):
                return await self.checkout(tg)
        if st.page=="profile" and text=="🔗 Реферальная ссылка":
            r=await self.call(tg,"/referrals");st.page="referral"
            return Screen(f"🔗 Реферальная программа\nРегистрации: {r['registrations']}\nИсполненные заказы: {r['simulated_orders']}\nСсылка для локального сайта: {self.site}?ref={r['code']}\nВознаграждения не начисляются.",[[BACK,HOME]])
        if st.page=="support":
            if text=="✉ Новое обращение":st.page="subject";return Screen("Введите тему обращения.",[[CANCEL]])
            if text in st.choices:st.ticket=st.choices[text];return await self.ticket_view(tg)
        if st.page=="subject":
            if not 1<=len(text)<=120:return Screen("Введите тему до 120 символов.",[[CANCEL]])
            st.subject=text;st.page="body";return Screen("Опишите проблему (до 3000 символов).",[[CANCEL]])
        if st.page=="body":
            if not 1<=len(text)<=3000:return Screen("Введите сообщение до 3000 символов.",[[CANCEL]])
            r=await self.call(tg,"/tickets","POST",{"subject":st.subject,"body":text});st.ticket=r["id"];return await self.ticket_view(tg)
        if st.page=="ticket" and text=="✍ Ответить":st.page="reply";return Screen("Введите ответ.",[[CANCEL]])
        if st.page=="ticket" and text=="✓ Закрыть":
            await self.call(tg,"/tickets/"+st.ticket+"/close","POST");return await self.ticket_view(tg)
        if st.page=="reply":
            if not 1<=len(text)<=3000:return Screen("Введите ответ до 3000 символов.",[[CANCEL]])
            await self.call(tg,"/tickets/"+st.ticket+"/reply","POST",{"body":text});return await self.ticket_view(tg)
        return await self.home(tg,"Выберите действие из меню.")
