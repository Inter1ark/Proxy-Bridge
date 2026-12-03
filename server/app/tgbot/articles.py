# -*- coding: utf-8 -*-
"""Short versions of blog articles for the bot. Each page is one caption (visible text under 1000
characters) under the article's photo; the buttons after the last page lead to the store or the key.
cta: (text key, callback data or URL). Deep links: t.me/<bot>?start=art_<id>, plus the aliases below."""

from .texts import SITE

ALIASES = {"claude": "claude", "ai": "claude", "gpt": "claude", "chatgpt": "claude", "ban": "ban", "vpn": "vpn"}

ARTICLES = {
    "claude": {
        "title": "Прокси для Claude и ChatGPT",
        "title_en": "Proxies for Claude and ChatGPT",
        "url": SITE + "/blog/rezidentskie-proksi-dlya-claude-i-chatgpt/",
        "photo": "art_rules",
        "cta": [("art.cta.isp", "s:isp"), ("art.cta.key", "m:plans"), ("art.cta.dl", "m:dl")],
        "ru": [
            "<b>Как стабильно пользоваться ChatGPT и Claude: статический резидентский прокси + ProxyBridge</b>\n\n"
            "Обычный VPN часто приводит к капчам, проверкам и блокировкам аккаунта: на одном адресе дата-центра сидят "
            "сотни людей, а сам адрес меняется при каждом подключении. Рабочая схема для десктопных приложений Claude и "
            "ChatGPT другая: статический резидентский (ISP) прокси из страны, где сервис официально работает, плюс "
            "программа, которая пускает через этот прокси только нужные приложения.\n\n"
            "<b>Почему именно статический резидентский</b>\n"
            "• Резидентский IP выглядит как обычный домашний адрес провайдера, а не дата-центр.\n"
            "• Статический: адрес не меняется неделями и месяцами, один и тот же на весь аккаунт.\n"
            "• Страны: США, Нидерланды, Германия, Великобритания, Польша и другие.\n"
            "• Ротирующиеся резидентские и дешёвые серверные прокси для постоянного аккаунта почти всегда заканчиваются проблемами.",

            "<b>Настройка за 5 шагов</b>\n\n"
            "1. Купи статический резидентский IP: в этом боте, на сайте или во вкладке «Получить прокси» в программе. "
            "Месяц 850 ₽, при оплате на год 650 ₽ в месяц, 75 стран.\n"
            "2. Установи ProxyBridge (Windows, macOS) и активируй ключ.\n"
            "3. Вкладка «Прокси»: прокси, купленный здесь с привязанным ключом, появится сам. Нажми «Проверить»: "
            "должны быть нужная страна и нормальная задержка.\n"
            "4. Вкладка «Главная»: добавь программы Claude и ChatGPT (десктопные приложения), назначь им этот прокси. "
            "Строку «Все остальные программы» оставь «Напрямую». Нажми «Подключить».\n"
            "5. Проверь: открой Claude или ChatGPT, в ProxyBridge в логе видны соединения к anthropic.com и openai.com "
            "через прокси. Если пользуешься веб-версией, назначь тот же прокси и браузеру.\n\n"
            "Теперь только Claude и ChatGPT идут через резидентский IP, остальной трафик компьютера как обычно.",

            "<b>Чтобы аккаунт не заблокировали</b>\n"
            "• Один статический IP на один аккаунт, не делись прокси с другими людьми.\n"
            "• Не мешай трафик: не заходи в аккаунт то через прокси, то без него.\n"
            "• DNS через прокси (есть в настройках ProxyBridge), так меньше утечек.\n"
            "• Свой VPN сначала, потом ProxyBridge: программа работает поверх VPN.\n"
            "• Часовой пояс и язык браузера под страну прокси; проверить, что видит сайт, можно на странице «Мой IP».\n"
            "• Если сервис просит подтверждение, проходи его с того же IP: смена страны посреди проверки только добавляет подозрений.\n\n"
            "<b>Частые ошибки</b>\n"
            "Прокси только браузеру, а приложение напрямую: аккаунт видит два адреса из разных стран. Дешёвый ротационный "
            "прокси: адрес меняется каждые минуты, для аккаунта это хуже серверного IP. Проверить прокси один раз и забыть: "
            "перед работой нажимай «Проверить».\n\n"
            "Итог: статический резидентский IP плюс ProxyBridge, который пускает через него только Claude и ChatGPT. "
            "Главное качество адреса и дисциплина: один IP на аккаунт, без прыжков.",
        ],
        "en": [
            "<b>Stable ChatGPT and Claude: a static residential proxy + ProxyBridge</b>\n\n"
            "A shared VPN often brings captchas, checks and account bans: hundreds of people sit on one datacenter address "
            "and it changes on every reconnect. The working setup for the Claude and ChatGPT desktop apps: a static "
            "residential (ISP) proxy in a country where the service works officially, plus an app that sends only those "
            "programs through it.\n\n"
            "<b>Steps</b>\n"
            "1. Buy a static residential IP here (from 650 RUB a month, 75 countries).\n"
            "2. Install ProxyBridge and activate the key.\n"
            "3. Proxies tab: the proxy bought here with a linked key appears by itself. Press Check.\n"
            "4. Home tab: add the Claude and ChatGPT apps, assign the proxy, keep \"All other programs\" direct, press Connect.\n"
            "5. Verify in the log: connections to anthropic.com and openai.com go through the proxy.\n\n"
            "Rules: one static IP per account, do not mix proxy and direct logins, DNS through the proxy, VPN first and "
            "ProxyBridge second, time zone and language of the browser match the proxy country.",
        ],
    },
    "ban": {
        "title": "Почему блокируют аккаунты ChatGPT и Claude",
        "title_en": "Why ChatGPT and Claude ban accounts",
        "url": SITE + "/blog/blokirovka-akkaunta-chatgpt-i-claude/",
        "photo": "art_rules",
        "cta": [("art.cta.dc", "s:dc"), ("art.cta.key", "m:plans")],
        "ru": [
            "<b>Почему ChatGPT и Claude блокируют аккаунты и как защитить свой</b>\n\n"
            "В ноябре 2026 подписчики ChatGPT Pro массово жаловались на отключённые аккаунты с ошибкой account_deactivated, "
            "осенью пользователи Claude теряли давние аккаунты после работы через VPN. Решение принимает автоматика, "
            "объяснять его никто не обязан, апелляции отклоняются за минуту. Проще заранее не давать поводов.\n\n"
            "<b>Что говорят сами сервисы</b>\n"
            "OpenAI при «подозрительной активности» первым шагом советует выключить VPN, прокси и Private Relay. "
            "Anthropic называет три основания: нарушения правил, аккаунт из неподдерживаемого региона, нарушение условий. "
            "Адрес подключения входит в сигналы, по которым система оценивает риск.\n\n"
            "<b>Почему общий VPN выглядит подозрительно</b>\n"
            "• На одном выходном адресе сотни человек, среди них боты и уже заблокированные.\n"
            "• Адрес не держится: утром Германия, днём Нидерланды, вечером Финляндия.\n"
            "• VPN-серверы стоят в дата-центрах, такие адреса известны базам сервисов.",

            "<b>Спокойная схема: один постоянный адрес</b>\n\n"
            "Системе безопасности понятнее всего человек, который каждый день заходит с одного адреса в одной стране. "
            "Нужен выделенный прокси, который принадлежит только тебе и не меняется: без сотен соседей, с чистой историей.\n\n"
            "Второе правило: через этот адрес идёт только работа с нейросетями. Если пустить через него весь компьютер, "
            "по нему пойдут обновления, торренты и фоновые программы, и чистый адрес станет таким же шумным, как VPN. "
            "В ProxyBridge правило ставится на программу: браузер или приложение ChatGPT и Claude через прокси, "
            "«Все остальные программы» напрямую.\n\n"
            "Третье правило: не прыгать между схемами. Сегодня прокси, завтра VPN, послезавтра напрямую: постоянный адрес "
            "теряет смысл. Выбери одну схему на всех устройствах.\n\n"
            "<b>Какой прокси</b>\n"
            "Выделенный на месяц: адрес закреплён за тобой весь срок. Режимы «По таймеру» и «Каждый запрос» не подходят "
            "совсем. Бесплатные и публичные прокси тоже нет: у них те же проблемы, что у бесплатных VPN.",

            "<b>Что ещё сделать для безопасности аккаунта</b>\n"
            "• Двухфакторный вход, никаких чужих устройств.\n"
            "• Свой аккаунт для каждого человека: общая подписка на команду запрещена правилами.\n"
            "• Удали расширения браузера, которые встраиваются в ChatGPT или Claude.\n"
            "• Регулярно выгружай данные: если аккаунт заблокируют, история останется у тебя.\n\n"
            "<b>Если аккаунт уже заблокирован</b>\n"
            "Прочитай письмо: там причина и ссылка на апелляцию. Опиши, откуда подключался, через какую сеть и для каких "
            "задач. Не заводи новый аккаунт сразу: правила это запрещают, и его блокируют быстрее первого.\n\n"
            "<b>Честно о регионах</b>\n"
            "Сервисы работают не во всех странах, и прокси этого не меняет. Статья для тех, кто законно пользуется "
            "нейросетями там, где они работают, и не хочет потерять аккаунт из-за чужой репутации общего адреса.",
        ],
        "en": [
            "<b>Why ChatGPT and Claude ban accounts and how to protect yours</b>\n\n"
            "Automatic systems deactivate accounts without an explanation. A shared VPN is the usual trigger: hundreds of "
            "people on one datacenter address, a different country on every reconnect.\n\n"
            "The calm setup: one dedicated address that belongs to you and never changes, used only for the AI apps. "
            "In ProxyBridge the rule is per program: the browser or the ChatGPT and Claude apps go through the proxy, "
            "everything else stays direct. Do not switch between proxy, VPN and direct logins.\n\n"
            "Also: two-factor login, one account per person, no browser extensions that hook into the services, regular "
            "data exports. If the account is already banned, appeal with the link from the email and do not create a new one at once.",
        ],
    },
    "multi": {
        "title": "Мультиаккаунтинг и прокси",
        "title_en": "Multiple accounts and proxies",
        "url": SITE + "/blog/multiakkaunting-i-proksi/",
        "photo": "art_proxies",
        "cta": [("art.cta.dc", "s:dc"), ("art.cta.key", "m:plans")],
        "ru": [
            "<b>Мультиаккаунтинг и прокси: как не связать аккаунты между собой</b>\n\n"
            "Аккаунты связывают не только по IP: их выдают общие cookies, одинаковый браузер и действия в одну минуту. "
            "Платформа видит адрес и тип подключения, хранилище браузера, параметры устройства (язык, часовой пояс, экран) "
            "и поведение. Совпало несколько признаков, и аккаунты считаются связанными, даже с разными IP.\n\n"
            "<b>Один аккаунт, один постоянный IP</b>\n"
            "У каждого аккаунта свой адрес, и он не меняется без причины. Аккаунт, который сегодня входит из одного города, "
            "завтра из другого, а послезавтра с IP на десятки людей, выглядит подозрительнее аккаунта без прокси. "
            "Берут статические прокси, закреплённые за тобой. Регион тоже держи последовательным.\n\n"
            "<b>Отдельный профиль браузера на аккаунт</b>\n"
            "Два аккаунта в одном профиле по очереди: cookies и кэш общие, и прокси это не исправит. Минимум: свой профиль "
            "под каждый аккаунт. Следи за синхронизацией с одним Google-аккаунтом, общим менеджером паролей и расширениями.",

            "<b>Время и поведение</b>\n"
            "Десять аккаунтов входят в одну минуту и делают одно и то же в одном порядке: совпадение по времени само по себе "
            "признак. Разноси сессии, не держи аккаунты открытыми одновременно. Первый вход с нового адреса делай спокойно: "
            "площадка может попросить код из почты или SMS.\n\n"
            "<b>Какие прокси подходят</b>\n"
            "Приватный, выданный только тебе, лучше общего. Мобильные и резидентские выглядят как абонентские подключения, "
            "серверные дешевле. Публичные списки не годятся совсем. Проверяй адрес до привязки аккаунта: страна, город, "
            "как его видят сервисы проверки IP.\n\n"
            "<b>Настольные программы</b>\n"
            "Мессенджеры и клиенты рекламных кабинетов часто не умеют прокси. В ProxyBridge на «Главной» каждой программе "
            "назначается свой прокси по имени процесса, «Все остальные программы» напрямую. Ограничение: все профили одной "
            "программы получат один прокси, профили Chrome разводятся прокси в настройках профиля или антидетекта.\n\n"
            "Прокси меняет только точку выхода: IP снижает риск связи, но правила площадки и поведение остаются за тобой.",
        ],
        "en": [
            "<b>Multiple accounts and proxies: how not to link them</b>\n\n"
            "Accounts get linked by cookies, the same browser, device parameters and actions at the same minute, not only by IP. "
            "Rules: one account, one static IP in a consistent region; a separate browser profile per account; sessions spread "
            "in time; a private proxy checked before the first login.\n\n"
            "Desktop programs without proxy settings get their own proxy in ProxyBridge by process name, everything else stays "
            "direct. All windows of one program share one proxy, so browser profiles need a proxy in the profile settings.",
        ],
    },
    "vpn": {
        "title": "Прокси не подключается: работа поверх VPN",
        "title_en": "The proxy does not connect: use it over a VPN",
        "url": SITE + "/blog/proksi-ne-podklyuchaetsya-rabota-cherez-vpn/",
        "photo": "art_proxies",
        "cta": [("art.cta.checker", SITE + "/proksi-cheker/"), ("art.cta.dl", "m:dl")],
        "ru": [
            "<b>Прокси не подключается из твоей сети: как работать с ним поверх VPN</b>\n\n"
            "Прокси куплен, продавец говорит, что он работает, а проверка показывает «нет ответа», и программы с правилом "
            "без интернета. Чаще всего прокси исправен, а соединение до него не пропускает сама сеть: корпоративный или "
            "гостевой Wi-Fi, провайдер, который режет SOCKS5 или диапазоны дата-центров, мобильный интернет с ограниченным списком сайтов.\n\n"
            "<b>Как убедиться, что дело в сети</b>\n"
            "• Вставь строку прокси в онлайн-чекер на сайте: он проверяет с нашего сервера. Работает там, но не в программе: причина в твоей сети.\n"
            "• Раздай интернет с телефона и повтори проверку.\n"
            "• Попробуй тип HTTP вместо SOCKS5: те же адрес, порт, логин и пароль.\n\n"
            "<b>Решение: прокси поверх VPN</b>\n"
            "VPN доставляет соединение до прокси, дальше всё как обычно: сайт видит адрес прокси. Цепочка: программа, "
            "ProxyBridge, VPN, прокси, сайт. Через прокси идут только выбранные программы, остальные через VPN.",

            "<b>Настройка по шагам</b>\n"
            "Порядок важен: сначала VPN, потом ProxyBridge.\n"
            "1. Включи VPN, проверь, что сайты открываются.\n"
            "2. В ProxyBridge на вкладке «Прокси» добавь прокси и нажми «Проверить»: должны появиться страна и задержка.\n"
            "3. На «Главной» добавь программы и назначь им прокси. «Все остальные программы» оставь «Напрямую»: они пойдут через VPN.\n"
            "4. Нажми «Подключить».\n"
            "5. Открой в браузере с правилом страницу «Мой IP» на сайте: там адрес и страна прокси.\n\n"
            "<b>Что учесть</b>\n"
            "• Два звена, задержки складываются.\n"
            "• Если VPN отключится, программы с правилом потеряют связь до его возвращения.\n"
            "• «DNS через прокси» можно оставить включённым.\n"
            "• На телефоне так не получится: Android и iOS разрешают одно подключение такого типа.\n\n"
            "<b>Когда это не поможет</b>\n"
            "Прокси не проходит и онлайн-чекер: он не работает, пиши продавцу. Ошибка и при включённом VPN: до адреса не "
            "пускает сам VPN, возьми прокси в другой стране. Прокси работает, а один сайт не открывается: ограничение сайта.",
        ],
        "en": [
            "<b>The proxy does not connect from your network: use it over a VPN</b>\n\n"
            "Often the proxy is fine and your network blocks the connection to it. Check the proxy with the online checker on "
            "the site, try mobile internet, try HTTP instead of SOCKS5. If the network is the cause, turn on your VPN first, "
            "then ProxyBridge: the VPN carries the connection to the proxy and sites see the proxy address. Only the programs "
            "with a rule go through the proxy, the rest keeps using the VPN. Not possible on phones: one tunnel at a time.",
        ],
    },
    "buy": {
        "title": "Как купить прокси в ProxyBridge",
        "title_en": "How to buy a proxy in ProxyBridge",
        "url": SITE + "/blog/kak-kupit-proksi-v-proxybridge/",
        "photo": "art_store",
        "cta": [("art.cta.store", "m:store")],
        "ru": [
            "<b>Как купить прокси в ProxyBridge: в боте, в программе и на сайте</b>\n\n"
            "Товары везде одинаковые. В этом боте: раздел «Купить прокси», данные приходят в чат, а с привязанным ключом "
            "прокси сразу появляется в программе. В программе: вкладка «Получить прокси». На сайте: страница «Купить прокси», "
            "ключ там не нужен.\n\n"
            "<b>Что продаётся</b>\n"
            "• Выделенный IPv4 на 30 дней: 400 ₽, трафик без лимита, около 70 стран, продлевается с тем же IP.\n"
            "• Статичный резидентский IP: от 650 ₽ в месяц, адрес домашнего провайдера, 75 стран.\n"
            "• За трафик: от 1 до 100 ГБ, страна, тип (мобильные, резидентские, дата-центр) и режим смены IP. Гигабайты не сгорают.\n\n"
            "Каждый прокси работает по HTTP и SOCKS5 с логином и паролем на одном порту.\n\n"
            "<b>Оплата и возврат</b>\n"
            "Карта или СБП (ЮKassa), криптовалюта (CryptoBot), в боте для ключей ещё Telegram Stars. Подписки нет, списание "
            "одно за заказ. Прокси создаётся обычно в пределах минуты; если не получилось, деньги возвращаются.",

            "<b>Что ты получаешь</b>\n"
            "Адрес, порт, логин и пароль в нескольких форматах: socks5://login:password@host:port, http://..., "
            "host:port:login:password для антидетектов и парсеров.\n\n"
            "<b>Как подключить</b>\n"
            "Прокси из бота с привязанным ключом или из программы уже во вкладке «Прокси». Нажми «Проверить»: задержка, "
            "внешний IP, страна и город. На «Главной» добавь программу кнопкой «Добавить программу» и выбери для неё "
            "прокси; весь компьютер: строка «Все остальные программы». Нажми «Подключить». Прокси с сайта добавляется "
            "вручную: вставь строку во вкладке «Прокси».\n\n"
            "<b>Продление и докупка</b>\n"
            "«На 30 дней» продлевается кнопкой «Продлить», пока срок не истёк, IP остаётся прежним. У прокси за трафик срока "
            "нет: когда объём закончится, нажми «Докупить трафик». В боте всё это в разделе «Мои прокси».\n\n"
            "<b>Правила</b>\n"
            "Нельзя спам и действия, нарушающие закон. Свои аккаунты, сбор открытых данных, проверки сайта из другой страны "
            "укладываются в правила.",
        ],
        "en": [
            "<b>How to buy a proxy in ProxyBridge</b>\n\n"
            "Here in the bot, in the app (Get proxies tab) or on the website. Products: a dedicated IPv4 for 30 days (400 RUB, "
            "unlimited traffic, about 70 countries), a static residential IP (from 650 RUB a month, 75 countries) and traffic "
            "per GB (mobile, residential, datacenter, rotation modes). HTTP and SOCKS5 on one port.\n\n"
            "Pay by card (RU), crypto or Stars for keys. The proxy is created within a minute, otherwise the money comes back. "
            "A proxy bought with a linked key appears in the app on the Proxies tab; press Check, assign it to a program on "
            "the Home tab and press Connect. Renew or top up under My proxies.",
        ],
    },
}

ORDER = ["claude", "ban", "multi", "vpn", "buy"]


def get(article_id: str) -> dict | None:
    return ARTICLES.get(ALIASES.get(article_id, article_id))
