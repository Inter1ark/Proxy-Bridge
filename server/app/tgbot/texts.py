"""Bot copy in Russian and English. t(lang, key, **values) formats one string."""

SITE = "https://www.proxybridge.org"

RU = {
    # menu
    "menu.about": "О программе",
    "menu.ai": "Проблемы с Claude/GPT?",
    "menu.articles": "Статьи",
    "art.list": "<b>Статьи</b>\n\nКороткие инструкции из блога ProxyBridge. Полные версии на сайте.",
    "art.site": "Читать на сайте",
    "art.all": "Все статьи",
    "art.cta.isp": "Купить резидентский IP",
    "art.cta.dc": "Купить выделенный IPv4",
    "art.cta.key": "Купить ключ ProxyBridge",
    "art.cta.dl": "Скачать программу",
    "art.cta.store": "Открыть магазин",
    "art.cta.checker": "Прокси-чекер онлайн",
    "menu.download": "Скачать",
    "menu.plans": "Купить ключ",
    "menu.store": "Купить прокси",
    "menu.me": "Мой кабинет",
    "menu.help": "Помощь",
    "menu.site": "Сайт",
    "menu.lang": "English",
    "back": "Назад",
    "home": "В меню",
    "cancel": "Отмена",
    "more": "Ещё",
    "prev": "Назад",
    "next": "Дальше",
    "skip": "Пропустить",
    "yes": "Да",
    "no": "Нет",

    "welcome": (
        "<b>ProxyBridge</b>: программа для настройки прокси на Windows и Mac, аналог Proxifier. "
        "Есть версии для Android и iPhone.\n\n"
        "Добавь прокси, выбери, какие программы через него пойдут (или весь компьютер), нажми «Подключить». "
        "Chrome через один адрес, Telegram через другой, остальное напрямую. HTTP и SOCKS5 с логином и паролем.\n\n"
        "Прокси можно купить прямо здесь: выделенные IPv4, резидентские и мобильные, 70+ стран. "
        "Купленный прокси сразу появляется в программе, всё в одном интерфейсе."
    ),
    "welcome.back": "С возвращением! Что делаем?",

    # about
    "about": (
        "<b>Как работает ProxyBridge</b>\n\n"
        "1. Добавь прокси на вкладке «Прокси». Форматы: socks5://user:pass@host:port, http://..., host:port:user:pass.\n"
        "2. Выбери программы. Каждой можно назначить свой прокси, а в строке «Все остальные программы» "
        "пустить через прокси весь компьютер.\n"
        "3. Нажми «Подключить». Правила меняются на лету, перезапуск не нужен.\n\n"
        "<b>Что умеет</b>\n"
        "• Отдельный прокси для каждой программы или один на всю систему\n"
        "• HTTP и SOCKS5, авторизация логином и паролем, UDP через SOCKS5\n"
        "• Проверка прокси: задержка, внешний IP, страна, город\n"
        "• Список прокси с именами, импорт из файла\n"
        "• Автозапуск, трей, подключение при старте, обновления\n"
        "• Работает вместе с WireGuard, AmneziaWG и другими VPN-клиентами\n"
        "• Android и iPhone: те же прокси и та же проверка, один ключ на ПК и телефон\n\n"
        "Windows 10/11 · macOS 12+ · Android 8+ · iOS 16+ · Open Source"
    ),
    "about.features": "Все возможности на сайте",

    # download
    "download": (
        "<b>Скачать ProxyBridge</b>\n\n"
        "Версия для компьютера работает без ключа в режиме активации: установи, вставь ключ, подключайся.\n\n"
        "🪟 <b>Windows 10/11</b>: установщик, около 30 МБ\n"
        "🍎 <b>macOS 12+</b>: pkg для Apple Silicon и Intel\n"
        "🤖 <b>Android 8+</b>: apk с сайта\n"
        "📱 <b>iPhone, iOS 16+</b>: через TestFlight\n\n"
        "Нет ключа? Купи его здесь: он придёт в чат сразу после оплаты."
    ),
    "dl.windows": "Windows",
    "dl.mac.arm": "macOS Apple Silicon",
    "dl.mac.x64": "macOS Intel",
    "dl.android": "Android apk",
    "dl.ios": "iPhone (TestFlight)",
    "dl.page": "Страница загрузок",

    # plans
    "plans": (
        "<b>Ключ ProxyBridge</b>\n\n"
        "Один ключ работает на двух устройствах, например на компьютере и телефоне. "
        "Ключ приходит в этот чат сразу после оплаты, активация в окне программы.\n\n"
        "💳 <b>1 месяц</b>: {month} ₽ или {month_s} ⭐\n"
        "💳 <b>3 месяца</b>: {m3} ₽ или {m3_s} ⭐, экономия 16%\n"
        "💎 <b>Навсегда</b>: {life} ₽ или {life_s} ⭐, без срока\n\n"
        "Оплата картой или СБП (ЮKassa), криптовалютой (CryptoBot) или Telegram Stars. "
        "Уже есть ключ? Продлить его и добавить устройства можно в кабинете."
    ),
    "plan.month": "1 месяц",
    "plan.3months": "3 месяца",
    "plan.lifetime": "Навсегда",
    "plans.renew": "Продлить мой ключ",
    "devices.title": (
        "<b>{plan}</b>\n\nСколько устройств должен покрывать ключ? В цену входят 2 устройства, "
        "каждое следующее стоит половину месячной цены в месяц."
    ),
    "devices.n": "{n} устройств: {price} ₽",
    "devices.n2": "2 устройства (входят): {price} ₽",
    "method.title": (
        "<b>{title}</b>\nУстройств: {devices}\n\n<b>К оплате: {rub} ₽</b>\n\nВыбери способ оплаты:"
    ),
    "method.yookassa": "Карта, СБП: {rub} ₽",
    "method.cryptobot": "Криптовалюта, CryptoBot: {rub} ₽",
    "method.xrocket": "Криптовалюта, xRocket: {rub} ₽",
    "method.stars": "Telegram Stars: {stars} ⭐",
    "email.ask": (
        "Куда ещё отправить ключ, кроме этого чата? Напиши email, чтобы получить копию на почту, "
        "или нажми «Без почты»."
    ),
    "email.use": "На {email}",
    "email.none": "Без почты",
    "email.bad": "Это не похоже на email. Напиши адрес вида name@example.com или нажми «Без почты».",
    "pay.ready": (
        "<b>Заказ создан</b>\n{title}\nСумма: <b>{rub} ₽</b>\n\n"
        "Нажми «Оплатить», оплата откроется в браузере. После оплаты вернись в этот чат: "
        "{what} придёт сюда автоматически. Если сообщения нет через минуту, нажми «Проверить оплату»."
    ),
    "pay.what.key": "ключ",
    "pay.what.renew": "подтверждение продления",
    "pay.what.devices": "подтверждение",
    "pay.what.proxy": "прокси",
    "pay.button": "Оплатить {rub} ₽",
    "pay.check": "Проверить оплату",
    "pay.pending": "Оплата пока не поступила. Если ты уже оплатил, подожди минуту и нажми ещё раз.",
    "pay.paid": "Оплата получена ✅ Ключ отправлен отдельным сообщением, он же есть в «Мои ключи».",
    "pay.closed": "Этот заказ закрыт. Начни заново: /start",
    "pay.error": "Платёжный сервис не ответил. Попробуй ещё раз через минуту или выбери другой способ.",

    "key.issued": (
        "<b>Оплата получена, спасибо!</b>\n\nТвой ключ ProxyBridge ({plan}):\n<code>{key}</code>\n\n"
        "1. Скачай программу: {site}/skachat/\n"
        "2. Вставь ключ в окно активации.\n"
        "Ключ работает на {devices} устройствах. Сохрани это сообщение, ключ всегда есть и в кабинете бота."
    ),
    "key.renewed": (
        "<b>Оплата получена, спасибо!</b>\n\nКлюч <code>{key}</code> продлён и действует {end}.\n"
        "Вводить его заново не нужно: если программа показала, что срок истёк, перезапусти её."
    ),
    "key.devices": (
        "<b>Оплата получена, спасибо!</b>\n\nК ключу <code>{key}</code> добавлено устройств: {added}. "
        "Теперь лимит {devices}. Активируй этот же ключ на новых устройствах."
    ),

    # cabinet
    "me": (
        "<b>Мой кабинет</b>\n\nЗдесь твои ключи и купленные прокси. Привяжи ключ, купленный на сайте или в программе, "
        "и прокси из бота появятся прямо в ProxyBridge."
    ),
    "me.keys": "Мои ключи",
    "me.keys.title": "<b>Мои ключи</b>\nНажми на ключ, чтобы продлить его или добавить устройства.",
    "me.key.line": "🔑 <code>{key}</code>\n{plan} · {end} · устройств {used} из {max}",
    "me.linked": "Привязан ключ <code>{key}</code>: прокси из бота попадают в программу.",
    "key.use": "Использовать для прокси",
    "pay.paid.proxy": "Оплата получена ✅ Прокси создаётся, данные придут в чат отдельным сообщением.",
    "me.proxies": "Мои прокси",
    "me.link": "Привязать ключ",
    "me.unlink": "Отвязать ключ",
    "me.web": "Веб-кабинет прокси",
    "me.email": "Почта: {email}",
    "me.email.none": "Указать почту",
    "me.nokeys": "Ключей пока нет. Купи ключ в меню или привяжи существующий.",
    "me.key.card": (
        "🔑 <code>{key}</code>\nТариф: {plan}\nСрок: {end}\nУстройств: {used} из {max}{linked}"
    ),
    "me.key.linked": "\nПривязан к этому чату: прокси из бота попадают в программу.",
    "me.key.expired": "истёк",
    "me.key.lifetime": "без срока",
    "me.key.until": "до {date}",
    "key.renew": "Продлить",
    "key.add": "Добавить устройства",
    "key.link.ask": "Пришли ключ вида PB-XXXX-XXXX-XXXX-XXXX одним сообщением.",
    "key.link.ok": "Ключ <code>{key}</code> привязан. Прокси, купленные здесь, появятся в программе на вкладке «Прокси».",
    "key.link.bad": "Такого ключа нет. Проверь символы и пришли ещё раз или нажми «Отмена».",
    "key.link.revoked": "Этот ключ отозван. Напиши в поддержку: /paysupport",
    "key.unlinked": "Ключ отвязан.",
    "renew.title": "<b>Продление ключа {key}</b>\nСейчас: {end}\n\nВыбери срок. Дни добавятся к текущему сроку.",
    "renew.lifetime": "Этот ключ бессрочный, продлевать не нужно.",
    "add.title": (
        "<b>Устройства для ключа {key}</b>\nСейчас лимит {max}, занято {used}.\n\n"
        "Сколько добавить? Цена считается до конца срока ключа{months}."
    ),
    "add.months": " ({n} мес.)",
    "add.n": "+{n}: {rub} ₽",
    "add.full": "У ключа уже максимум устройств ({max}).",
    "add.expired": "Срок ключа истёк, сначала продли его.",
    "email.set.ask": "Напиши email. На него будут приходить копии ключей и напоминания об окончании срока.",
    "email.set.ok": "Почта сохранена: {email}",

    # store
    "store.head": "<b>Купить прокси</b>",
    "store.dc.block": (
        "🖥 <b>Выделенный IPv4</b>: от {price} ₽ в месяц, срок от 1 до 6 месяцев, трафик без лимита, адрес только твой. "
        "Для браузера, парсинга, тестов из другой страны.\nСтран: {n}\n{flags}"
    ),
    "store.isp.block": (
        "🏠 <b>Статичный резидентский IP</b>: от {price} ₽ в месяц, адрес домашнего провайдера, закреплён за тобой. "
        "Для рекламных кабинетов, маркетплейсов и аккаунтов.\nСтран: {n}\n{flags}"
    ),
    "store.tr.block": (
        "📶 <b>Трафик, за ГБ</b>: мобильные {mobile} ₽/ГБ, резидентские {residential} ₽/ГБ, дата-центр {datacenter} ₽/ГБ. "
        "Статичный IP, ротация по таймеру или на каждый запрос.\nСтран: {n}\n{flags}"
    ),
    "store.tail": "HTTP и SOCKS5 с логином и паролем на одном порту. Данные придут в этот чат сразу после выдачи.",
    "store.dc": "Выделенный IPv4",
    "store.isp": "Резидентский IP",
    "store.traffic": "Трафик за ГБ",
    "store.unavailable": "Этот раздел магазина временно недоступен. Попробуй позже или напиши в поддержку.",
    "store.pick.country": "<b>{product}</b>\n\nВыбери страну, всего {n}. Популярные в начале списка:",
    "store.dc.title": "Выделенный IPv4",
    "store.dc.term": "<b>Выделенный IPv4 {flag} {country}</b>\n\nНа какой срок? Чем дольше, тем дешевле месяц.",
    "store.isp.title": "Статичный резидентский IP",
    "store.isp.term": "<b>Резидентский IP {flag} {country}</b>\n\nНа какой срок? Чем дольше, тем дешевле месяц.",
    "store.isp.term.n": "{n} мес.: {rub} ₽ ({month} ₽/мес.)",
    "store.tr.type": (
        "<b>Прокси за трафик</b>\nСтран: {n}\n\nВыбери тип:\n"
        "📱 Мобильные: адреса сотовых операторов, {mobile} ₽/ГБ\n"
        "🏠 Резидентские: адреса домашних провайдеров, {residential} ₽/ГБ\n"
        "🖥 Дата-центр: быстрые и дешёвые, {datacenter} ₽/ГБ"
    ),
    "tr.mobile": "Мобильные",
    "tr.residential": "Резидентские",
    "tr.datacenter": "Дата-центр",
    "store.tr.rotation": (
        "<b>{type} {flag} {country}</b>\n\nКак менять IP?\n"
        "• Статичный: один адрес, пока он доступен у оператора\n"
        "• По таймеру: новый адрес каждые N минут\n"
        "• На каждый запрос: новый адрес на каждое соединение"
    ),
    "rot.static": "Статичный",
    "rot.interval": "По таймеру",
    "rot.request": "На каждый запрос",
    "store.tr.ttl": "Через сколько минут менять адрес?",
    "ttl.n": "{n} мин.",
    "store.tr.gb": "<b>{type} {flag} {country}, {rotation}</b>\n\nСколько гигабайт? Цена {price} ₽ за ГБ, трафик не сгорает.",
    "gb.n": "{n} ГБ: {rub} ₽",
    "gb.other": "Другое число",
    "gb.ask": "Напиши число гигабайт от {min} до {max}.",
    "gb.bad": "Нужно целое число от {min} до {max}.",
    "store.confirm": "<b>{title}</b>\n\n<b>К оплате: {rub} ₽</b>\n\nВыбери способ оплаты:",
    "store.err.unavailable": "В этой стране такого прокси сейчас нет. Выбери другую страну или тип.",
    "store.err.out_of_stock": "Сейчас нет свободных прокси этого вида. Попробуй позже, мы уже знаем о проблеме.",
    "store.err.vendor": "Поставщик не ответил. Попробуй через минуту.",
    "store.err.generic": "Не получилось оформить заказ ({code}). Попробуй ещё раз или напиши в поддержку.",
    "store.paid": "<b>Оплата получена ✅</b>\nСоздаём прокси, обычно это занимает до минуты. Данные придут отдельным сообщением.",
    "store.ready": (
        "<b>Прокси готов</b> {flag} {country}\n{title}\n\n"
        "Сервер: <code>{host}</code>\nПорт: <code>{port}</code>\nЛогин: <code>{login}</code>\nПароль: <code>{password}</code>\n\n"
        "Строка для вставки в ProxyBridge:\n<code>socks5://{login}:{password}@{host}:{port}</code>\n"
        "HTTP работает на том же порту.{tail}"
    ),
    "store.ready.inapp": "\n\nПрокси уже добавлен в программу: открой вкладку «Прокси» в ProxyBridge.",
    "store.ready.web": "\n\nВсе прокси также доступны в веб-кабинете: {url}",
    "store.ready.expires": "\nДействует до {date}.",
    "store.ready.gb": "\nТрафик: {gb} ГБ.",
    "store.failed": (
        "<b>Не удалось выдать прокси</b>\nЗаказ S{id}. {refund}\nЕсли вопросы остались, напиши в поддержку: /paysupport"
    ),
    "store.failed.refunded": "Деньги вернутся на карту автоматически, обычно в течение нескольких дней.",
    "store.failed.manual": "Мы уже видим заказ и вернём деньги или выдадим прокси вручную.",
    "store.manual": "Заказ S{id} проверяется вручную, это займёт немного времени. Напишем сюда, как только прокси будет готов.",
    "store.renewed": "<b>Оплата получена ✅</b>\nПрокси {host}:{port} продлён, новый срок до {date}.",
    "store.topup": "<b>Оплата получена ✅</b>\nК прокси {host}:{port} добавлено {gb} ГБ.",

    # my proxies
    "px.none": "Купленных прокси пока нет.",
    "px.list": "<b>Мои прокси</b>\n\nНажми на прокси, чтобы увидеть данные и действия.",
    "px.item": "{flag} {country} · {kind}{status}",
    "px.kind.dc": "IPv4",
    "px.kind.isp": "Резидентский",
    "px.kind.traffic": "{type}, {gb} ГБ",
    "px.status.provisioning": " · создаётся",
    "px.status.expired": " · истёк",
    "px.status.exhausted": " · трафик закончился",
    "px.card": (
        "<b>{flag} {country} · {title}</b>\n\n"
        "Сервер: <code>{host}</code>\nПорт: <code>{port}</code>\nЛогин: <code>{login}</code>\nПароль: <code>{password}</code>\n\n"
        "<code>socks5://{login}:{password}@{host}:{port}</code>{extra}"
    ),
    "px.card.pending": "<b>{flag} {country} · {title}</b>\n\nПрокси ещё создаётся, данные придут в чат через минуту.",
    "px.expires": "\nСрок: до {date}",
    "px.traffic": "\nТрафик: {used} из {total} ГБ",
    "px.rotation": "\nРотация: {rotation}",
    "px.renew": "Продлить на {days} дней: {rub} ₽",
    "px.renew.isp": "Продлить на {n} мес.: {rub} ₽",
    "px.topup": "Докупить трафик",
    "px.refresh": "Сменить IP",
    "px.refresh.ok": "Адрес обновлён.",
    "px.refresh.often": "Менять IP можно не чаще раза в 30 секунд.",
    "px.renew.pending": "Продление уже оформлено и скоро применится.",
    "px.topup.title": "<b>Докупить трафик</b>\n{flag} {country}, {type}. Сколько гигабайт?",
    "px.web.title": (
        "<b>Веб-кабинет</b>\n\nПо этой ссылке твои прокси открываются на сайте, в любом браузере. "
        "Ссылка секретная, не делись ею:\n{url}"
    ),

    # help
    "help": (
        "<b>Помощь</b>\n\n"
        "<b>Нужен ли свой прокси?</b> Да, ProxyBridge направляет трафик через прокси, который ты добавишь. "
        "Купить его можно здесь в разделе «Купить прокси».\n\n"
        "<b>Сколько устройств?</b> Два на один ключ, например ПК и телефон. Можно докупить до 10.\n\n"
        "<b>Работает с VPN?</b> Да, выключать WireGuard, AmneziaWG и похожие клиенты не нужно.\n\n"
        "<b>Ключ не пришёл или не активируется?</b> Нажми «Поддержка» и напиши номер заказа или ключ, "
        "ответим в течение суток. Если помочь не получится, вернём деньги.\n\n"
        "<b>Возврат.</b> Условия: {site}/legal/refund.html\n"
        "Оферта: {site}/legal/offer.html"
    ),
    "help.support": "Поддержка",
    "help.faq": "Частые вопросы на сайте",
    "help.stars": "Как пополнить Stars",
    "support": (
        "Поддержка: support@proxybridge.org или @inter1ark.\n"
        "Напиши номер заказа или ключ, ответим в течение суток."
    ),
    "terms": (
        "Покупка означает согласие с офертой: {site}/legal/offer.html\n"
        "Политика конфиденциальности: {site}/legal/privacy.html"
    ),
    "lang.set": "Язык: русский.",
    "unknown": "Не понял. Открой меню: /start",
    "stars.pay": "<b>{title}</b>\n\nСчёт на {stars} ⭐ отправлен ниже, нажми в нём «Заплатить». Нет звёзд на балансе? Как пополнить: /stars",
}

EN = {
    "menu.about": "About the app",
    "menu.ai": "Claude/GPT problems?",
    "menu.articles": "Articles",
    "art.list": "<b>Articles</b>\n\nShort guides from the ProxyBridge blog. Full versions on the website (Russian).",
    "art.site": "Read on the website",
    "art.all": "All articles",
    "art.cta.isp": "Buy a residential IP",
    "art.cta.dc": "Buy a dedicated IPv4",
    "art.cta.key": "Buy a ProxyBridge key",
    "art.cta.dl": "Download the app",
    "art.cta.store": "Open the store",
    "art.cta.checker": "Online proxy checker",
    "menu.download": "Download",
    "menu.plans": "Buy a key",
    "menu.store": "Buy proxies",
    "menu.me": "My account",
    "menu.help": "Help",
    "menu.site": "Website",
    "menu.lang": "Русский",
    "back": "Back",
    "home": "Menu",
    "cancel": "Cancel",
    "more": "More",
    "prev": "Back",
    "next": "Next",
    "skip": "Skip",
    "yes": "Yes",
    "no": "No",

    "welcome": (
        "<b>ProxyBridge</b>: an app that sets up proxies on Windows and Mac, a Proxifier alternative. "
        "Android and iPhone versions too.\n\n"
        "Add a proxy, pick the programs that go through it (or the whole computer), press Connect. "
        "Chrome through one address, Telegram through another, the rest directly. HTTP and SOCKS5 with a login and password.\n\n"
        "Buy proxies right here: dedicated IPv4, residential and mobile, 70+ countries. "
        "A bought proxy appears in the app at once, everything in one interface."
    ),
    "welcome.back": "Welcome back! What shall we do?",

    "about": (
        "<b>How ProxyBridge works</b>\n\n"
        "1. Add a proxy on the Proxies tab. Formats: socks5://user:pass@host:port, http://..., host:port:user:pass.\n"
        "2. Pick the programs. Each can have its own proxy, and the row \"All other programs\" sends the whole "
        "computer through one.\n"
        "3. Press Connect. Rules change on the fly, no restart needed.\n\n"
        "<b>Features</b>\n"
        "• A separate proxy per program or one for the whole system\n"
        "• HTTP and SOCKS5, login and password auth, UDP over SOCKS5\n"
        "• Proxy check: latency, external IP, country, city\n"
        "• A named proxy list, import from a file\n"
        "• Autostart, tray, connect on launch, updates\n"
        "• Works alongside WireGuard, AmneziaWG and other VPN clients\n"
        "• Android and iPhone: the same proxies and checks, one key for PC and phone\n\n"
        "Windows 10/11 · macOS 12+ · Android 8+ · iOS 16+ · Open Source"
    ),
    "about.features": "All features on the website",

    "download": (
        "<b>Download ProxyBridge</b>\n\n"
        "Install, paste the key into the activation window, connect.\n\n"
        "🪟 <b>Windows 10/11</b>: installer, about 30 MB\n"
        "🍎 <b>macOS 12+</b>: pkg for Apple Silicon and Intel\n"
        "🤖 <b>Android 8+</b>: apk from the website\n"
        "📱 <b>iPhone, iOS 16+</b>: via TestFlight\n\n"
        "No key yet? Buy one here: it arrives in this chat right after the payment."
    ),
    "dl.windows": "Windows",
    "dl.mac.arm": "macOS Apple Silicon",
    "dl.mac.x64": "macOS Intel",
    "dl.android": "Android apk",
    "dl.ios": "iPhone (TestFlight)",
    "dl.page": "Downloads page",

    "plans": (
        "<b>ProxyBridge key</b>\n\n"
        "One key works on two devices, a computer and a phone for example. "
        "The key arrives in this chat right after the payment, activation is in the app window.\n\n"
        "💳 <b>1 month</b>: {month} RUB or {month_s} ⭐\n"
        "💳 <b>3 months</b>: {m3} RUB or {m3_s} ⭐, 16% off\n"
        "💎 <b>Lifetime</b>: {life} RUB or {life_s} ⭐, no expiry\n\n"
        "Pay by card (YooKassa, Russian cards), crypto (CryptoBot) or Telegram Stars. "
        "Already have a key? Renew it or add devices in My account."
    ),
    "plan.month": "1 month",
    "plan.3months": "3 months",
    "plan.lifetime": "Lifetime",
    "plans.renew": "Renew my key",
    "devices.title": (
        "<b>{plan}</b>\n\nHow many devices should the key cover? 2 devices are included, "
        "each extra one costs half of the monthly price per month."
    ),
    "devices.n": "{n} devices: {price} RUB",
    "devices.n2": "2 devices (included): {price} RUB",
    "method.title": "<b>{title}</b>\nDevices: {devices}\n\n<b>Total: {rub} RUB</b>\n\nPick a payment method:",
    "method.yookassa": "Card (RU), SBP: {rub} RUB",
    "method.cryptobot": "Crypto via CryptoBot: {rub} RUB",
    "method.xrocket": "Crypto via xRocket: {rub} RUB",
    "method.stars": "Telegram Stars: {stars} ⭐",
    "email.ask": "Where else should the key go, besides this chat? Send an email for a copy, or press No email.",
    "email.use": "To {email}",
    "email.none": "No email",
    "email.bad": "That does not look like an email. Send something like name@example.com or press No email.",
    "pay.ready": (
        "<b>Order created</b>\n{title}\nAmount: <b>{rub} RUB</b>\n\n"
        "Press Pay, the payment opens in the browser. Then come back to this chat: "
        "the {what} arrives here automatically. If nothing comes within a minute, press Check payment."
    ),
    "pay.what.key": "key",
    "pay.what.renew": "renewal confirmation",
    "pay.what.devices": "confirmation",
    "pay.what.proxy": "proxy",
    "pay.button": "Pay {rub} RUB",
    "pay.check": "Check payment",
    "pay.pending": "No payment yet. If you have paid, wait a minute and press again.",
    "pay.paid": "Payment received ✅ The key was sent as a separate message and is also under My keys.",
    "pay.closed": "This order is closed. Start again: /start",
    "pay.error": "The payment service did not answer. Try again in a minute or pick another method.",

    "key.issued": (
        "<b>Payment received, thank you!</b>\n\nYour ProxyBridge key ({plan}):\n<code>{key}</code>\n\n"
        "1. Download the app: {site}/skachat/?lang=en\n"
        "2. Paste the key into the activation window.\n"
        "The key works on {devices} devices. Keep this message, the key is also in My account here."
    ),
    "key.renewed": (
        "<b>Payment received, thank you!</b>\n\nThe key <code>{key}</code> is renewed and works {end}.\n"
        "No need to enter it again: if the app said the key expired, restart it."
    ),
    "key.devices": (
        "<b>Payment received, thank you!</b>\n\nDevices added to <code>{key}</code>: {added}. "
        "The limit is now {devices}. Activate the same key on the new devices."
    ),

    "me": (
        "<b>My account</b>\n\nYour keys and the proxies you bought. Link a key bought on the website or in the app, "
        "and proxies from this bot appear right inside ProxyBridge."
    ),
    "me.keys": "My keys",
    "me.keys.title": "<b>My keys</b>\nTap a key to renew it or add devices.",
    "me.key.line": "🔑 <code>{key}</code>\n{plan} · {end} · devices {used} of {max}",
    "me.linked": "Linked key <code>{key}</code>: proxies from the bot go into the app.",
    "key.use": "Use for proxies",
    "pay.paid.proxy": "Payment received ✅ The proxy is being created, the details come in a separate message.",
    "me.proxies": "My proxies",
    "me.link": "Link a key",
    "me.unlink": "Unlink the key",
    "me.web": "Web cabinet",
    "me.email": "Email: {email}",
    "me.email.none": "Set an email",
    "me.nokeys": "No keys yet. Buy one in the menu or link an existing key.",
    "me.key.card": "🔑 <code>{key}</code>\nPlan: {plan}\nTerm: {end}\nDevices: {used} of {max}{linked}",
    "me.key.linked": "\nLinked to this chat: proxies from the bot go into the app.",
    "me.key.expired": "expired",
    "me.key.lifetime": "no expiry",
    "me.key.until": "until {date}",
    "key.renew": "Renew",
    "key.add": "Add devices",
    "key.link.ask": "Send the key like PB-XXXX-XXXX-XXXX-XXXX in one message.",
    "key.link.ok": "The key <code>{key}</code> is linked. Proxies bought here appear in the app on the Proxies tab.",
    "key.link.bad": "No such key. Check the characters and send it again, or press Cancel.",
    "key.link.revoked": "This key is revoked. Contact support: /paysupport",
    "key.unlinked": "The key is unlinked.",
    "renew.title": "<b>Renew the key {key}</b>\nNow: {end}\n\nPick a term. The days are added to the current end.",
    "renew.lifetime": "This key never expires, no renewal needed.",
    "add.title": (
        "<b>Devices for the key {key}</b>\nLimit {max}, in use {used}.\n\n"
        "How many to add? The price covers the rest of the key's term{months}."
    ),
    "add.months": " ({n} mo.)",
    "add.n": "+{n}: {rub} RUB",
    "add.full": "The key already has the maximum of {max} devices.",
    "add.expired": "The key has expired, renew it first.",
    "email.set.ask": "Send your email. Key copies and end-of-term reminders will go there.",
    "email.set.ok": "Email saved: {email}",

    "store.head": "<b>Buy proxies</b>",
    "store.dc.block": (
        "🖥 <b>Dedicated IPv4</b>: from {price} RUB a month, 1 to 6 months, unlimited traffic, the address is yours alone. "
        "For browsing, scraping, tests from another country.\nCountries: {n}\n{flags}"
    ),
    "store.isp.block": (
        "🏠 <b>Static residential IP</b>: from {price} RUB a month, a home ISP address assigned to you. "
        "For ad accounts, marketplaces and long-lived accounts.\nCountries: {n}\n{flags}"
    ),
    "store.tr.block": (
        "📶 <b>Traffic, per GB</b>: mobile {mobile} RUB/GB, residential {residential} RUB/GB, datacenter {datacenter} RUB/GB. "
        "Static IP, rotation by timer or per request.\nCountries: {n}\n{flags}"
    ),
    "store.tail": "HTTP and SOCKS5 with a login and password on one port. The details arrive in this chat as soon as the proxy is ready.",
    "store.dc": "Dedicated IPv4",
    "store.isp": "Residential IP",
    "store.traffic": "Traffic per GB",
    "store.unavailable": "This part of the store is unavailable right now. Try later or contact support.",
    "store.pick.country": "<b>{product}</b>\n\nPick a country, {n} in all. Popular ones first:",
    "store.dc.title": "Dedicated IPv4",
    "store.dc.term": "<b>Dedicated IPv4 {flag} {country}</b>\n\nFor how long? Longer terms make the month cheaper.",
    "store.isp.title": "Static residential IP",
    "store.isp.term": "<b>Residential IP {flag} {country}</b>\n\nFor how long? Longer terms make the month cheaper.",
    "store.isp.term.n": "{n} mo.: {rub} RUB ({month} RUB/mo.)",
    "store.tr.type": (
        "<b>Proxies per GB</b>\nCountries: {n}\n\nPick a type:\n"
        "📱 Mobile: carrier addresses, {mobile} RUB/GB\n"
        "🏠 Residential: home ISP addresses, {residential} RUB/GB\n"
        "🖥 Datacenter: fast and cheap, {datacenter} RUB/GB"
    ),
    "tr.mobile": "Mobile",
    "tr.residential": "Residential",
    "tr.datacenter": "Datacenter",
    "store.tr.rotation": (
        "<b>{type} {flag} {country}</b>\n\nHow should the IP change?\n"
        "• Static: one address while the carrier keeps it\n"
        "• By timer: a new address every N minutes\n"
        "• Per request: a new address for every connection"
    ),
    "rot.static": "Static",
    "rot.interval": "By timer",
    "rot.request": "Per request",
    "store.tr.ttl": "Change the address every how many minutes?",
    "ttl.n": "{n} min",
    "store.tr.gb": "<b>{type} {flag} {country}, {rotation}</b>\n\nHow many gigabytes? {price} RUB per GB, traffic never expires.",
    "gb.n": "{n} GB: {rub} RUB",
    "gb.other": "Another number",
    "gb.ask": "Send the number of gigabytes from {min} to {max}.",
    "gb.bad": "A whole number from {min} to {max}, please.",
    "store.confirm": "<b>{title}</b>\n\n<b>Total: {rub} RUB</b>\n\nPick a payment method:",
    "store.err.unavailable": "This proxy type is out of stock in that country. Pick another country or type.",
    "store.err.out_of_stock": "No free proxies of this kind right now. Try later, we already know.",
    "store.err.vendor": "The supplier did not answer. Try again in a minute.",
    "store.err.generic": "Could not create the order ({code}). Try again or contact support.",
    "store.paid": "<b>Payment received ✅</b>\nCreating the proxy, usually under a minute. The details come in a separate message.",
    "store.ready": (
        "<b>Proxy ready</b> {flag} {country}\n{title}\n\n"
        "Host: <code>{host}</code>\nPort: <code>{port}</code>\nLogin: <code>{login}</code>\nPassword: <code>{password}</code>\n\n"
        "Line for ProxyBridge:\n<code>socks5://{login}:{password}@{host}:{port}</code>\n"
        "HTTP works on the same port.{tail}"
    ),
    "store.ready.inapp": "\n\nThe proxy is already in the app: open the Proxies tab in ProxyBridge.",
    "store.ready.web": "\n\nAll your proxies are also in the web cabinet: {url}",
    "store.ready.expires": "\nValid until {date}.",
    "store.ready.gb": "\nTraffic: {gb} GB.",
    "store.failed": "<b>Could not issue the proxy</b>\nOrder S{id}. {refund}\nQuestions: /paysupport",
    "store.failed.refunded": "The money returns to your card automatically, usually within a few days.",
    "store.failed.manual": "We see the order and will refund or issue the proxy by hand.",
    "store.manual": "Order S{id} is being checked by hand, it takes a little time. We will write here once the proxy is ready.",
    "store.renewed": "<b>Payment received ✅</b>\nThe proxy {host}:{port} is renewed until {date}.",
    "store.topup": "<b>Payment received ✅</b>\n{gb} GB added to the proxy {host}:{port}.",

    "px.none": "No proxies bought yet.",
    "px.list": "<b>My proxies</b>\n\nTap a proxy to see its details and actions.",
    "px.item": "{flag} {country} · {kind}{status}",
    "px.kind.dc": "IPv4",
    "px.kind.isp": "Residential",
    "px.kind.traffic": "{type}, {gb} GB",
    "px.status.provisioning": " · creating",
    "px.status.expired": " · expired",
    "px.status.exhausted": " · out of traffic",
    "px.card": (
        "<b>{flag} {country} · {title}</b>\n\n"
        "Host: <code>{host}</code>\nPort: <code>{port}</code>\nLogin: <code>{login}</code>\nPassword: <code>{password}</code>\n\n"
        "<code>socks5://{login}:{password}@{host}:{port}</code>{extra}"
    ),
    "px.card.pending": "<b>{flag} {country} · {title}</b>\n\nThe proxy is still being created, the details come within a minute.",
    "px.expires": "\nTerm: until {date}",
    "px.traffic": "\nTraffic: {used} of {total} GB",
    "px.rotation": "\nRotation: {rotation}",
    "px.renew": "Renew for {days} days: {rub} RUB",
    "px.renew.isp": "Renew for {n} mo.: {rub} RUB",
    "px.topup": "Top up traffic",
    "px.refresh": "Change IP",
    "px.refresh.ok": "The address is refreshed.",
    "px.refresh.often": "The IP can change once in 30 seconds.",
    "px.renew.pending": "A renewal is already paid and applies soon.",
    "px.topup.title": "<b>Top up traffic</b>\n{flag} {country}, {type}. How many gigabytes?",
    "px.web.title": (
        "<b>Web cabinet</b>\n\nThis link opens your proxies on the website in any browser. "
        "The link is secret, do not share it:\n{url}"
    ),

    "help": (
        "<b>Help</b>\n\n"
        "<b>Do I need my own proxy?</b> Yes, ProxyBridge routes traffic through a proxy you add. "
        "You can buy one here under Buy proxies.\n\n"
        "<b>How many devices?</b> Two per key, a PC and a phone for example. Up to 10 can be bought.\n\n"
        "<b>Does it work with a VPN?</b> Yes, no need to turn off WireGuard, AmneziaWG and similar clients.\n\n"
        "<b>The key did not arrive or does not activate?</b> Press Support and send the order number or the key, "
        "we answer within a day. If we cannot help, we refund.\n\n"
        "<b>Refunds.</b> Terms: {site}/legal/refund.html\n"
        "Offer: {site}/legal/offer.html"
    ),
    "help.support": "Support",
    "help.faq": "FAQ on the website",
    "help.stars": "How to top up Stars",
    "support": "Support: support@proxybridge.org or @inter1ark.\nSend the order number or the key, we answer within a day.",
    "terms": "Buying means you accept the offer: {site}/legal/offer.html\nPrivacy policy: {site}/legal/privacy.html",
    "lang.set": "Language: English.",
    "unknown": "Did not get that. Open the menu: /start",
    "stars.pay": "<b>{title}</b>\n\nThe invoice for {stars} ⭐ is below, press Pay in it. No Stars on the balance? How to top up: /stars",
}


def t(lang: str, name: str, /, **values) -> str:
    table = EN if lang == "en" else RU
    text = table.get(name) or RU.get(name) or name
    values.setdefault("site", SITE)
    try:
        return text.format(**values)
    except (KeyError, IndexError):
        return text
