"""The ProxyBridge sales bot: menu, keys, proxy store and account, in Russian and English.

One live message: every screen is a photo with a caption and buttons, and a button press edits that
message in place (editMessageMedia), so the chat does not fill with old menus. A typed command or
text edits the last menu message too (its id is kept in TgUser.state["mid"]); only invoices and the
deliveries after a payment (hooks.py) are new messages.

handle_update(db, update) returns the list of Bot API calls that answer one update (api.send sends
them). Payments: YooKassa, CryptoBot and xRocket open a payment page and the server's order pollers notice the
payment and call the hooks that deliver the key or the proxy; Telegram Stars invoices, pre-checkout
and payment updates are handled by app.stars.
"""

import html
import json
import logging
import re
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import plans as pricing
from .. import stars
from ..config import settings
from ..errors import ApiError
from ..keys import normalize_key
from ..models import License, Order, StoreOrder, StoreProxy, TgUser, from_db, to_db, utcnow
from ..orders import add_devices_quote, check_order_with_provider
from ..plans import PLANS, get_public_plan
from ..routers.checkout import EMAIL_RE, _create_payment
from ..store import pricing as store_pricing
from ..store import service as store
from . import articles
from .texts import SITE, t

logger = logging.getLogger("proxybridge.tgbot")

PAGE = 16  # countries per page (two columns)
POPULAR = ["US", "DE", "NL", "GB", "FR", "TR", "KZ", "PL", "ES", "IT", "CA", "JP", "UA", "AE", "SG", "BR"]
GB_OPTIONS = (1, 2, 3, 5, 10, 20, 50)
TTL_OPTIONS = (5, 10, 30, 60, 180, 720, 1440)
TR_TYPES = ("mobile", "residential", "datacenter")
CATALOG_TTL = 120
CAPTION_MAX = 1024
METHOD_CODES = {"y": "yookassa", "c": "cryptobot", "x": "xrocket", "s": "stars"}


@dataclass
class View:
    """One screen: a photo (media name), a caption and buttons. It replaces the live message."""
    text: str
    markup: dict | None = None
    photo: str = "welcome"


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def esc(value) -> str:
    return html.escape(str(value if value is not None else ""), quote=False)


def flag(code: str) -> str:
    code = (code or "").upper()
    if len(code) != 2 or not code.isalpha():
        return "🌐"
    return "".join(chr(0x1F1E6 + ord(c) - 65) for c in code)


def kb(*rows) -> dict:
    return {"inline_keyboard": [r for r in rows if r]}


def btn(text: str, data: str) -> dict:
    return {"text": text, "callback_data": data[:64]}


def url_btn(text: str, url: str) -> dict:
    return {"text": text, "url": url}


def msg(chat_id: int, text: str, markup: dict | None = None) -> dict:
    call = {"method": "sendMessage", "chat_id": chat_id, "text": text[:4096], "parse_mode": "HTML",
            "disable_web_page_preview": True}
    if markup:
        call["reply_markup"] = markup
    return call


def date_text(dt, lang: str) -> str:
    end = from_db(dt) + timedelta(hours=3)  # Moscow time
    return f"{end:%d.%m.%Y}" if lang != "en" else f"{end:%Y-%m-%d}"


def bot_username() -> str:
    return settings.STARS_BOT_USERNAME or ""


def deep_link(arg: str) -> str:
    return f"https://t.me/{bot_username()}?start={arg}" if bot_username() else SITE


def plan_name(plan, lang: str) -> str:
    return t(lang, f"plan.{plan.id}") if plan.id in PLANS else plan.title


def rub(lang: str) -> str:
    return "RUB" if lang == "en" else "₽"


def home_row(lang: str) -> list[dict]:
    return [btn("‹ " + t(lang, "home"), "m:home")]


def back_row(lang: str, data: str) -> list[dict]:
    return [btn("‹ " + t(lang, "back"), data)]


def menu_kb(lang: str) -> dict:
    return kb([btn("🤖 " + t(lang, "menu.ai"), "a:claude:0")],
              [btn("🔑 " + t(lang, "menu.plans"), "m:plans"), btn("🌍 " + t(lang, "menu.store"), "m:store")],
              [btn("👤 " + t(lang, "menu.me"), "m:me"), btn("⬇️ " + t(lang, "menu.download"), "m:dl")],
              [btn("ℹ️ " + t(lang, "menu.about"), "m:about"), btn("❓ " + t(lang, "menu.help"), "m:help")],
              [url_btn("🌐 " + t(lang, "menu.site"), SITE + ("/?lang=en" if lang == "en" else "/")),
               btn("🇬🇧 English" if lang != "en" else "🇷🇺 Русский", "m:lang")])


# ---------------------------------------------------------------------------
# Users and dialog state
# ---------------------------------------------------------------------------

def get_user(db: Session, chat_id: int, tg_from: dict | None = None) -> TgUser:
    user = db.get(TgUser, chat_id)
    tg_from = tg_from or {}
    if user is None:
        user = TgUser(chat_id=chat_id, lang="ru" if stars.is_ru(tg_from.get("language_code")) else "en",
                      cabinet="W-" + secrets.token_urlsafe(30)[:30])
        db.add(user)
    user.username = (tg_from.get("username") or user.username or "")[:64]
    user.first_name = (tg_from.get("first_name") or user.first_name or "")[:128]
    user.last_seen = to_db(utcnow())
    user.blocked = False
    db.commit()
    return user


def state(user: TgUser) -> dict:
    try:
        data = json.loads(user.state or "{}")
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def set_state(db: Session, user: TgUser, data: dict | None) -> None:
    user.state = json.dumps(data or {}, ensure_ascii=False)[:2048]
    db.commit()


def update_state(db: Session, user: TgUser, **changes) -> dict:
    data = state(user)
    for k, v in changes.items():
        if v is None:
            data.pop(k, None)
        else:
            data[k] = v
    set_state(db, user, data)
    return data


def clear_dialog(db: Session, user: TgUser) -> None:
    """Drop drafts and awaited input, keep the live message id."""
    set_state(db, user, {"mid": state(user).get("mid")})


# ---------------------------------------------------------------------------
# Rendering: the live message
# ---------------------------------------------------------------------------

class Ctx:
    def __init__(self, db: Session, user: TgUser, chat_id: int, cq: dict | None = None):
        self.db, self.user, self.chat_id, self.cq = db, user, chat_id, cq
        self.lang = user.lang or "ru"
        m = (cq or {}).get("message") or {}
        self.cq_mid = m.get("message_id")
        self.target_is_text = bool(self.cq_mid) and not (m.get("photo") or m.get("caption"))

    def target_mid(self) -> int | None:
        return self.cq_mid or state(self.user).get("mid")

    def pay_url_from_message(self) -> str | None:
        for row in (((self.cq or {}).get("message") or {}).get("reply_markup") or {}).get("inline_keyboard", []):
            for b in row:
                if b.get("url") and not b["url"].startswith("tg://"):
                    return b["url"]
        return None


def render(ctx: Ctx, view: View) -> list[dict]:
    """Edit the live message into the view, or send it as a new message when there is none."""
    text = view.text[:CAPTION_MAX]
    media = {"type": "photo", "media": f"@media:{view.photo}", "caption": text, "parse_mode": "HTML"}
    calls = []
    target = ctx.target_mid()
    if target and not ctx.target_is_text:
        call = {"method": "editMessageMedia", "chat_id": ctx.chat_id, "message_id": target, "media": media}
        if view.markup:
            call["reply_markup"] = view.markup
        return [call]
    if target:
        # an old text-only message cannot become a photo: replace it
        calls.append({"method": "deleteMessage", "chat_id": ctx.chat_id, "message_id": target})
    old = state(ctx.user).get("mid")
    if old and old != target:
        calls.append({"method": "deleteMessage", "chat_id": ctx.chat_id, "message_id": old})
    call = {"method": "sendPhoto", "chat_id": ctx.chat_id, "photo": f"@media:{view.photo}", "caption": text, "parse_mode": "HTML"}
    if view.markup:
        call["reply_markup"] = view.markup
    calls.append(call)
    return calls


def remember_live_message(db: Session, calls: list[dict], results: list[dict]) -> None:
    """After sending: keep the id of the photo message that is now the live one."""
    for call, res in zip(calls, results):
        if call.get("method") not in ("sendPhoto", "editMessageMedia") or not res or not res.get("ok"):
            continue
        result = res.get("result")
        mid = result.get("message_id") if isinstance(result, dict) else None
        chat_id = call.get("chat_id")
        if not mid or not chat_id:
            continue
        user = db.get(TgUser, chat_id)
        if user is not None and state(user).get("mid") != mid:
            update_state(db, user, mid=mid)


# ---------------------------------------------------------------------------
# Catalog cache
# ---------------------------------------------------------------------------

_catalog_cache: dict = {"at": 0.0, "data": None}
_catalog_lock = threading.Lock()


def catalog() -> dict:
    with _catalog_lock:
        if _catalog_cache["data"] is not None and time.time() - _catalog_cache["at"] < CATALOG_TTL:
            return _catalog_cache["data"]
    try:
        data = store.catalog()
    except Exception as exc:  # noqa: BLE001
        logger.warning("bot catalog failed: %s", exc)
        data = _catalog_cache["data"] or {"dc": None, "isp": None, "traffic": None}
    with _catalog_lock:
        _catalog_cache.update(at=time.time(), data=data)
    return data


def country_name(code: str, lang: str) -> str:
    info = store.country_info(code)
    return info["en"] if lang == "en" else info["ru"]


def sorted_countries(items: list[dict], lang: str) -> list[dict]:
    def key(c):
        code = c["code"]
        pop = POPULAR.index(code) if code in POPULAR else len(POPULAR)
        return (pop, c["en"] if lang == "en" else c["ru"])
    return sorted(items, key=key)


def flags_line(items: list[dict], lang: str, limit: int = 80) -> str:
    codes = [c["code"] for c in sorted_countries(items, lang)]
    line = "".join(flag(c) for c in codes[:limit])
    if len(codes) > limit:
        line += (" and %d more" if lang == "en" else " и ещё %d") % (len(codes) - limit)
    return line


def country_keyboard(items: list[dict], page: int, product: str, lang: str, back: str) -> dict:
    items = sorted_countries(items, lang)
    pages = max(1, (len(items) + PAGE - 1) // PAGE)
    page = max(0, min(page, pages - 1))
    chunk = items[page * PAGE:(page + 1) * PAGE]
    rows = []
    for i in range(0, len(chunk), 2):
        rows.append([btn(f"{flag(c['code'])} {c['en'] if lang == 'en' else c['ru']}", f"sc:{product}:{c['code']}")
                     for c in chunk[i:i + 2]])
    nav = []
    if page > 0:
        nav.append(btn("‹ " + t(lang, "prev"), f"sp:{product}:{page - 1}"))
    if pages > 1:
        nav.append(btn(f"{page + 1}/{pages}", f"sp:{product}:{page}"))
    if page < pages - 1:
        nav.append(btn(t(lang, "next") + " ›", f"sp:{product}:{page + 1}"))
    rows.append(nav)
    rows.append(back_row(lang, back))
    return kb(*rows)


# ---------------------------------------------------------------------------
# Screens
# ---------------------------------------------------------------------------

def screen_home(lang: str, first: bool) -> View:
    return View(t(lang, "welcome") if first else t(lang, "welcome.back"), menu_kb(lang), "welcome")


def screen_about(lang: str) -> View:
    markup = kb([btn("⬇️ " + t(lang, "menu.download"), "m:dl"), btn("🔑 " + t(lang, "menu.plans"), "m:plans")],
                [url_btn(t(lang, "about.features"), SITE + "/vozmozhnosti/" + ("?lang=en" if lang == "en" else ""))],
                home_row(lang))
    return View(t(lang, "about"), markup, "about")


def screen_download(lang: str) -> View:
    q = "?lang=en" if lang == "en" else ""
    markup = kb([url_btn("🪟 " + t(lang, "dl.windows"), SITE + "/skachat/" + q + "#windows")],
                [url_btn("🍎 " + t(lang, "dl.mac.arm"), SITE + "/skachat/" + q + "#macos"),
                 url_btn("🍎 " + t(lang, "dl.mac.x64"), SITE + "/skachat/" + q + "#macos")],
                [url_btn("🤖 " + t(lang, "dl.android"), SITE + "/skachat/" + q + "#android"),
                 url_btn("📱 " + t(lang, "dl.ios"), SITE + "/skachat/" + q + "#ios")],
                [btn("🔑 " + t(lang, "menu.plans"), "m:plans")], home_row(lang))
    return View(t(lang, "download"), markup, "download")


def screen_plans(lang: str) -> View:
    p = PLANS
    text = t(lang, "plans", month=p["month"].price_rub, month_s=p["month"].price_stars,
             m3=p["3months"].price_rub, m3_s=p["3months"].price_stars,
             life=p["lifetime"].price_rub, life_s=p["lifetime"].price_stars)
    rows = [[btn(f"{plan_name(pl, lang)}: {pl.price_rub} {rub(lang)}", f"p:{pl.id}")] for pl in PLANS.values()]
    rows.append([btn("🔁 " + t(lang, "plans.renew"), "me:keys")])
    rows.append(home_row(lang))
    return View(text, kb(*rows), "plans")


def screen_devices(lang: str, plan) -> View:
    rows = [[btn(t(lang, "devices.n2", price=pricing.price_rub(plan, 2)), f"pd:{plan.id}:2")]]
    for n in range(3, pricing.MAX_TOTAL_DEVICES + 1):
        rows.append([btn(t(lang, "devices.n", n=n, price=pricing.price_rub(plan, n)), f"pd:{plan.id}:{n}")])
    rows.append(back_row(lang, "m:plans"))
    return View(t(lang, "devices.title", plan=plan_name(plan, lang)), kb(*rows), "plans")


def method_rows(lang: str, prefix: str, amount: int, stars_price: int | None, back: str) -> dict:
    rows = [[btn("💳 " + t(lang, "method.yookassa", rub=amount), f"{prefix}:y")],
            [btn("₿ " + t(lang, "method.cryptobot", rub=amount), f"{prefix}:c")],
            [btn("🚀 " + t(lang, "method.xrocket", rub=amount), f"{prefix}:x")]]
    if stars_price:
        rows.append([btn("⭐ " + t(lang, "method.stars", stars=stars_price), f"{prefix}:s")])
    rows.append(back_row(lang, back))
    return kb(*rows)


def screen_methods(lang: str, plan, devices: int) -> View:
    amount = pricing.price_rub(plan, devices)
    text = t(lang, "method.title", title=plan_name(plan, lang), devices=devices, rub=amount)
    return View(text, method_rows(lang, f"pm:{plan.id}:{devices}", amount, pricing.price_stars(plan, devices), f"p:{plan.id}"), "plans")


def screen_help(lang: str) -> View:
    q = "?lang=en" if lang == "en" else ""
    markup = kb([btn("💬 " + t(lang, "help.support"), "h:sup"), btn("⭐ " + t(lang, "help.stars"), "h:stars")],
                [btn("📚 " + t(lang, "menu.articles"), "a:list"), url_btn(t(lang, "help.faq"), SITE + "/" + q + "#faq")],
                home_row(lang))
    return View(t(lang, "help"), markup, "help")


# ---------------------------------------------------------------------------
# Articles
# ---------------------------------------------------------------------------

def screen_articles(lang: str) -> View:
    rows = [[btn("📄 " + (a["title_en"] if lang == "en" else a["title"]), f"a:{aid}:0")]
            for aid, a in ((i, articles.ARTICLES[i]) for i in articles.ORDER)]
    rows.append(home_row(lang))
    return View(t(lang, "art.list"), kb(*rows), "help")


def screen_article(lang: str, article_id: str, page: int) -> View:
    art = articles.get(article_id)
    if art is None:
        return screen_articles(lang)
    aid = articles.ALIASES.get(article_id, article_id)
    pages = art.get(lang) or art["ru"]
    page = max(0, min(page, len(pages) - 1))
    text = pages[page]
    nav = []
    if page > 0:
        nav.append(btn("‹ " + t(lang, "prev"), f"a:{aid}:{page - 1}"))
    if len(pages) > 1:
        nav.append(btn(f"{page + 1}/{len(pages)}", f"a:{aid}:{page}"))
    if page < len(pages) - 1:
        nav.append(btn(t(lang, "next") + " ›", f"a:{aid}:{page + 1}"))
    rows = [nav]
    if page == len(pages) - 1:
        for key, target in art.get("cta", []):
            rows.append([url_btn(t(lang, key), target) if target.startswith("http") else btn(t(lang, key), target)])
    rows.append([url_btn("🌐 " + t(lang, "art.site"), art["url"])])
    rows.append([btn("📚 " + t(lang, "art.all"), "a:list"), btn("‹ " + t(lang, "home"), "m:home")])
    return View(text, kb(*rows), art.get("photo", "about"))


def screen_support(lang: str) -> View:
    return View(t(lang, "support"), kb(back_row(lang, "m:help")), "help")


def screen_stars_help(lang: str) -> View:
    rows = list(stars._topup_keyboard(lang != "en")["inline_keyboard"])
    rows.append(back_row(lang, "m:help"))
    return View(stars._stars_help_text(lang != "en"), kb(*rows), "plans")


# ---------------------------------------------------------------------------
# Account
# ---------------------------------------------------------------------------

def user_licenses(db: Session, user: TgUser) -> list[License]:
    keys: list[str] = []
    if user.license_key:
        keys.append(user.license_key)
    orders = db.scalars(select(Order).where(Order.status == "paid", Order.key.isnot(None),
                                            (Order.tg_chat_id == user.chat_id)
                                            | (Order.provider_payment_id.like(f"{user.chat_id}:%")))
                        .order_by(Order.id.desc())).all()
    for o in orders:
        for k in (o.key, o.renew_key):
            if k and k not in keys:
                keys.append(k)
    out = []
    for k in keys:
        lic = db.scalar(select(License).where(License.key == k))
        if lic is not None and not lic.revoked:
            out.append(lic)
    return out


def license_end(lic: License, lang: str) -> str:
    if lic.expires_at is None:
        return t(lang, "me.key.lifetime")
    if lic.is_expired():
        return t(lang, "me.key.expired") + f" ({date_text(lic.expires_at, lang)})"
    return t(lang, "me.key.until", date=date_text(lic.expires_at, lang))


def screen_me(lang: str, user: TgUser, note: str = "") -> View:
    rows = [[btn("🔑 " + t(lang, "me.keys"), "me:keys"), btn("🌍 " + t(lang, "me.proxies"), "me:px")],
            [btn(("🔗 " + t(lang, "me.link")) if not user.license_key else ("✂️ " + t(lang, "me.unlink")),
                 "me:link" if not user.license_key else "me:unlink"),
             btn("🌐 " + t(lang, "me.web"), "me:web")],
            [btn("✉️ " + (t(lang, "me.email", email=user.email) if user.email else t(lang, "me.email.none")), "me:email")],
            home_row(lang)]
    text = t(lang, "me")
    if user.license_key:
        text += "\n\n" + t(lang, "me.linked", key=user.license_key)
    if note:
        text += "\n\n" + note
    return View(text, kb(*rows), "cabinet")


def key_summary(lic: License, lang: str) -> str:
    plan = pricing.get_plan(lic.plan_id)
    return t(lang, "me.key.line", key=lic.key, plan=plan_name(plan, lang) if plan else esc(lic.plan_id),
             end=license_end(lic, lang), used=len(lic.devices), max=lic.max_devices())


def screen_keys(db: Session, lang: str, user: TgUser) -> View:
    lics = user_licenses(db, user)
    if not lics:
        return View(t(lang, "me.nokeys"), kb([btn("🔑 " + t(lang, "menu.plans"), "m:plans"),
                                              btn("🔗 " + t(lang, "me.link"), "me:link")], back_row(lang, "m:me")), "cabinet")
    lines, rows = [], []
    for lic in lics[:8]:
        lines.append(key_summary(lic, lang))
        rows.append([btn(f"🔑 {lic.key}", f"kc:{lic.id}")])
    rows.append(back_row(lang, "m:me"))
    return View(t(lang, "me.keys.title") + "\n\n" + "\n\n".join(lines), kb(*rows), "cabinet")


def own_license(db: Session, user: TgUser, lic_id: int) -> License | None:
    lic = db.get(License, lic_id)
    if lic is None or lic.revoked:
        return None
    if lic.key == user.license_key or any(x.id == lic.id for x in user_licenses(db, user)):
        return lic
    return None


def screen_key(lang: str, user: TgUser, lic: License, note: str = "") -> View:
    plan = pricing.get_plan(lic.plan_id)
    text = t(lang, "me.key.card", key=lic.key, plan=plan_name(plan, lang) if plan else esc(lic.plan_id),
             end=license_end(lic, lang), used=len(lic.devices), max=lic.max_devices(),
             linked=t(lang, "me.key.linked") if user.license_key == lic.key else "")
    if note:
        text += "\n\n" + note
    row = []
    if lic.expires_at is not None or lic.plan_id == "trial":
        row.append(btn("🔁 " + t(lang, "key.renew"), f"rn:{lic.id}"))
    if lic.plan_id != "trial" and not lic.is_expired() and lic.max_devices() < pricing.MAX_TOTAL_DEVICES:
        row.append(btn("➕ " + t(lang, "key.add"), f"ad:{lic.id}"))
    rows = [row]
    if user.license_key != lic.key:
        rows.append([btn("🔗 " + t(lang, "key.use"), f"kl:{lic.id}")])
    rows.append(back_row(lang, "me:keys"))
    return View(text, kb(*rows), "cabinet")


def screen_renew(lang: str, lic: License) -> View:
    if lic.expires_at is None and lic.plan_id != "trial":
        return View(t(lang, "renew.lifetime"), kb(back_row(lang, f"kc:{lic.id}")), "plans")
    devices = lic.max_devices()
    rows = [[btn(f"{plan_name(pl, lang)}: {pricing.price_rub(pl, devices)} {rub(lang)}", f"rp:{lic.id}:{pl.id}")] for pl in PLANS.values()]
    rows.append(back_row(lang, f"kc:{lic.id}"))
    return View(t(lang, "renew.title", key=lic.key, end=license_end(lic, lang)), kb(*rows), "plans")


def screen_renew_methods(lang: str, lic: License, plan) -> View:
    devices = lic.max_devices()
    amount = pricing.price_rub(plan, devices)
    text = t(lang, "method.title", title=f"{t(lang, 'key.renew')}: {plan_name(plan, lang)}, {lic.key}", devices=devices, rub=amount)
    return View(text, method_rows(lang, f"rm:{lic.id}:{plan.id}", amount, pricing.price_stars(plan, devices), f"rn:{lic.id}"), "plans")


def screen_add(lang: str, lic: License) -> View:
    if lic.is_expired():
        return View(t(lang, "add.expired"), kb([btn("🔁 " + t(lang, "key.renew"), f"rn:{lic.id}")], back_row(lang, f"kc:{lic.id}")), "plans")
    room = pricing.MAX_TOTAL_DEVICES - lic.max_devices()
    if room <= 0:
        return View(t(lang, "add.full", max=lic.max_devices()), kb(back_row(lang, f"kc:{lic.id}")), "plans")
    months = pricing.months_left(lic.expires_at, to_db(utcnow()))
    rows = [[btn(t(lang, "add.n", n=n, rub=add_devices_quote(lic, n)["rub"]), f"an:{lic.id}:{n}")] for n in range(1, room + 1)]
    rows.append(back_row(lang, f"kc:{lic.id}"))
    text = t(lang, "add.title", key=lic.key, max=lic.max_devices(), used=len(lic.devices),
             months=t(lang, "add.months", n=months) if months else "")
    return View(text, kb(*rows), "plans")


def screen_add_methods(lang: str, lic: License, count: int) -> View:
    quote = add_devices_quote(lic, count)
    text = t(lang, "method.title", title=f"{t(lang, 'key.add')}: +{count}, {lic.key}", devices=lic.max_devices() + count, rub=quote["rub"])
    return View(text, method_rows(lang, f"am:{lic.id}:{count}", quote["rub"], quote["stars"], f"ad:{lic.id}"), "plans")


# ---------------------------------------------------------------------------
# License purchases
# ---------------------------------------------------------------------------

def ask_email(ctx: Ctx, buy: dict) -> View:
    """Before a new key is paid: offer the saved email, a typed one, or none."""
    update_state(ctx.db, ctx.user, buy=buy, await_="email", draft=None)
    rows = []
    if ctx.user.email:
        rows.append([btn("✉️ " + t(ctx.lang, "email.use", email=ctx.user.email), "em:use")])
    rows.append([btn(t(ctx.lang, "email.none"), "em:skip")])
    rows.append([btn(t(ctx.lang, "cancel"), "m:plans")])
    return View(t(ctx.lang, "email.ask"), kb(*rows), "plans")


def finish_license_order(ctx: Ctx, buy: dict) -> tuple[View, list[dict]]:
    """Create the order for a key, a renewal or extra devices. Returns the payment screen and extra calls."""
    db, user, chat_id, lang = ctx.db, ctx.user, ctx.chat_id, ctx.lang
    clear_dialog(db, user)
    kind = buy.get("kind")
    method = buy.get("method")
    plan = get_public_plan(buy.get("plan"))
    email = (buy.get("email") or "").strip().lower()
    lic = db.get(License, buy["lic_id"]) if buy.get("lic_id") else None
    closed = View(t(lang, "pay.closed"), kb(home_row(lang)), "plans")
    if kind != "new":
        if lic is None or lic.revoked:
            return closed, []
        email = email or lic.email or user.email or ""
        if kind == "add":
            plan = get_public_plan(lic.plan_id)
    if plan is None or method not in METHOD_CODES.values():
        return closed, []

    devices = add_devices = renew_key = None
    if kind == "new":
        devices = int(buy.get("devices") or pricing.base_devices())
        amount = pricing.price_rub(plan, devices)
        title = f"{plan_name(plan, lang)}, {devices} {'devices' if lang == 'en' else 'устр.'}"
        what = t(lang, "pay.what.key")
        description = f"ProxyBridge: {plan.title}" + (f", устройств: {devices}" if devices > pricing.base_devices() else "")
    elif kind == "renew":
        renew_key = lic.key
        devices = lic.max_devices()
        amount = pricing.price_rub(plan, devices)
        title = f"{t(lang, 'key.renew')}: {plan_name(plan, lang)}, {lic.key}"
        what = t(lang, "pay.what.renew")
        description = f"ProxyBridge: продление ключа, {plan.title}"
    else:
        renew_key = lic.key
        add_devices = int(buy.get("count") or 1)
        amount = add_devices_quote(lic, add_devices)["rub"]
        title = f"{t(lang, 'key.add')}: +{add_devices}, {lic.key}"
        what = t(lang, "pay.what.devices")
        description = f"ProxyBridge: дополнительные устройства ({add_devices}) к ключу"

    if method == "stars":
        if kind == "add":
            order = stars.new_order(db, plan, email, chat_id, renew_key=renew_key, add_devices=add_devices,
                                    amount_stars=add_devices_quote(lic, add_devices)["stars"])
        else:
            order = stars.new_order(db, plan, email, chat_id, renew_key=renew_key, devices=devices)
        order.tg_chat_id = chat_id
        db.commit()
        view = View(t(lang, "stars.pay", stars=order.amount_stars, title=esc(title)), kb(home_row(lang)), "plans")
        return view, [stars._invoice(chat_id, order, lang != "en")]

    token = secrets.token_urlsafe(24)
    try:
        provider_id, pay_url = _create_payment(method, amount, description, token)
    except ApiError:
        return View(t(lang, "pay.error"), kb(back_row(lang, "m:plans")), "plans"), []
    order = Order(token=token, plan_id=plan.id, email=email, method=method, amount_rub=amount,
                  provider_payment_id=provider_id, renew_key=renew_key, devices=devices, add_devices=add_devices,
                  tg_chat_id=chat_id)
    db.add(order)
    db.commit()
    return payment_view(lang, title, amount, what, pay_url, f"chk:{token}", "plans"), []


def payment_view(lang: str, title: str, amount: int, what: str, pay_url: str, check: str, photo: str, note: str = "") -> View:
    text = t(lang, "pay.ready", title=esc(title), rub=amount, what=what)
    if note:
        text += "\n\n" + note
    return View(text, kb([url_btn("💳 " + t(lang, "pay.button", rub=amount), pay_url)],
                         [btn("🔄 " + t(lang, "pay.check"), check)], home_row(lang)), photo)


def check_license_order(ctx: Ctx, token: str) -> View:
    db, lang = ctx.db, ctx.lang
    order = db.scalar(select(Order).where(Order.token == token))
    if order is None or order.tg_chat_id != ctx.chat_id:
        return View(t(lang, "pay.closed"), kb(home_row(lang)), "plans")
    if order.status == "pending" and order.method != "stars":
        try:
            order = check_order_with_provider(db, order)
        except Exception as exc:  # noqa: BLE001
            logger.warning("bot: order %s check failed: %s", order.id, exc)
    if order.status == "paid":
        return View(t(lang, "pay.paid"), kb([btn("🔑 " + t(lang, "me.keys"), "me:keys")], home_row(lang)), "plans")
    if order.status == "pending":
        plan = get_public_plan(order.plan_id)
        title = plan_name(plan, lang) if plan else order.plan_id
        pay_url = ctx.pay_url_from_message()
        if pay_url:
            return payment_view(lang, title, order.amount_rub, t(lang, "pay.what.key"), pay_url, f"chk:{token}", "plans",
                                note=t(lang, "pay.pending"))
        return View(t(lang, "pay.pending"), kb([btn("🔄 " + t(lang, "pay.check"), f"chk:{token}")], home_row(lang)), "plans")
    return View(t(lang, "pay.closed"), kb(home_row(lang)), "plans")


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------

def store_owner(db: Session, user: TgUser):
    """Proxies go to the linked key when it is active (then the app shows them), else to the bot's web cabinet."""
    if user.license_key:
        lic = db.scalar(select(License).where(License.key == user.license_key))
        if lic is not None and not lic.revoked and not lic.is_expired():
            return lic
    return store.WebOwner(user.cabinet)


def owner_keys(user: TgUser) -> list[str]:
    return [user.cabinet] + ([user.license_key] if user.license_key else [])


def web_cabinet_url(user: TgUser) -> str:
    return f"{SITE}/kupit-proksi/#c={user.cabinet}"


def screen_store(lang: str) -> View:
    cat = catalog()
    dc, isp, tr = cat.get("dc"), cat.get("isp"), cat.get("traffic")
    prices = {k: int(round(v)) for k, v in ((tr or {}).get("gb_price_rub") or {}).items()}
    isp_terms = (isp or {}).get("terms", [])
    isp_min = min((x["price_rub_month"] for x in isp_terms), default=settings.STORE_ISP_PRICE_RUB)
    parts = [t(lang, "store.head")]
    if dc:
        dc_terms = dc.get("terms") or []
        dc_min = min((x["price_rub_month"] for x in dc_terms), default=dc["price_rub"])
        parts.append(t(lang, "store.dc.block", price=dc_min, n=len(dc["countries"]), flags=flags_line(dc["countries"], lang)))
    if isp:
        parts.append(t(lang, "store.isp.block", price=isp_min, n=len(isp["countries"]), flags=flags_line(isp["countries"], lang)))
    if tr:
        parts.append(t(lang, "store.tr.block", mobile=prices.get("mobile", "?"), residential=prices.get("residential", "?"),
                       datacenter=prices.get("datacenter", "?"), n=len(tr["countries"]), flags=flags_line(tr["countries"], lang, 40)))
    if not (dc or isp or tr):
        parts.append(t(lang, "store.unavailable"))
    parts.append(t(lang, "store.tail"))
    text = "\n\n".join(parts)
    if len(text) > CAPTION_MAX:  # too many flags: keep the first line of each block
        text = "\n\n".join(p.split("\n")[0] if 0 < i < len(parts) - 1 else p for i, p in enumerate(parts))
    rows = []
    if dc:
        rows.append([btn("🖥 " + t(lang, "store.dc") + f": {min((x['price_rub_month'] for x in (dc.get('terms') or [])), default=dc['price_rub'])} {rub(lang)}/{'mo' if lang == 'en' else 'мес'}", "s:dc")])
    if isp:
        rows.append([btn("🏠 " + t(lang, "store.isp") + f": {isp_min} {rub(lang)}/{'mo' if lang == 'en' else 'мес'}", "s:isp")])
    if tr:
        rows.append([btn("📶 " + t(lang, "store.traffic"), "s:tr")])
    rows.append([btn("📋 " + t(lang, "me.proxies"), "me:px")])
    rows.append(home_row(lang))
    return View(text, kb(*rows), "store")


def store_title(lang: str, product: str, params: dict) -> str:
    code = params.get("country", "")
    name = f"{flag(code)} {country_name(code, lang)}" if code else ""
    if product == "dc":
        return f"{t(lang, 'store.dc.title')}, {name}, {params.get('months', 1)} {'mo.' if lang == 'en' else 'мес.'}"
    if product == "isp":
        return f"{t(lang, 'store.isp.title')}, {name}, {params.get('months', 1)} {'mo.' if lang == 'en' else 'мес.'}"
    if product == "traffic":
        rot = t(lang, f"rot.{params.get('rotation', 'static')}")
        if params.get("rotation") == "interval" and params.get("ttl"):
            rot += f" ({params['ttl']} {'min' if lang == 'en' else 'мин'})"
        return f"{t(lang, 'tr.' + params.get('type', 'mobile'))}, {name}, {params.get('gb')} {'GB' if lang == 'en' else 'ГБ'}, {rot}"
    if product == "dc_renew":
        return t(lang, "key.renew") + " " + ("proxy" if lang == "en" else "прокси")
    if product == "topup":
        return f"{t(lang, 'px.topup')}: {params.get('gb')} {'GB' if lang == 'en' else 'ГБ'}"
    return product


def store_countries(product: str) -> list[dict] | None:
    cat = catalog()
    if product == "dc" and cat.get("dc"):
        return cat["dc"]["countries"]
    if product == "isp" and cat.get("isp"):
        return cat["isp"]["countries"]
    if product == "tr" and cat.get("traffic"):
        return cat["traffic"]["countries"]
    return None


def store_photo(product: str) -> str:
    return {"dc": "dc", "isp": "isp", "tr": "traffic", "traffic": "traffic"}.get(product, "store")


def screen_store_countries(ctx: Ctx, product: str, page: int) -> View:
    lang = ctx.lang
    items = store_countries(product)
    if not items:
        return View(t(lang, "store.unavailable"), kb(back_row(lang, "m:store")), "store")
    if product == "tr":
        draft = state(ctx.user).get("draft") or {}
        if draft.get("type") not in TR_TYPES:
            return screen_traffic_types(lang)
        title = t(lang, "tr." + draft["type"])
        back = "s:tr"
    else:
        title = t(lang, "store.dc.title") if product == "dc" else t(lang, "store.isp.title")
        back = "m:store"
        update_state(ctx.db, ctx.user, draft={"product": product}, await_=None)
    text = t(lang, "store.pick.country", product=title, n=len(items))
    return View(text, country_keyboard(items, page, product, lang, back), store_photo(product))


def screen_traffic_types(lang: str) -> View:
    tr = catalog().get("traffic")
    if not tr:
        return View(t(lang, "store.unavailable"), kb(back_row(lang, "m:store")), "store")
    prices = {k: int(round(v)) for k, v in (tr.get("gb_price_rub") or {}).items()}
    unit = "RUB/GB" if lang == "en" else "₽/ГБ"
    text = t(lang, "store.tr.type", mobile=prices.get("mobile", "?"), residential=prices.get("residential", "?"),
             datacenter=prices.get("datacenter", "?"), n=len(tr["countries"]))
    rows = [[btn(f"📱 {t(lang, 'tr.mobile')}: {prices.get('mobile', '?')} {unit}", "stt:mobile")],
            [btn(f"🏠 {t(lang, 'tr.residential')}: {prices.get('residential', '?')} {unit}", "stt:residential")],
            [btn(f"🖥 {t(lang, 'tr.datacenter')}: {prices.get('datacenter', '?')} {unit}", "stt:datacenter")],
            back_row(lang, "m:store")]
    return View(text, kb(*rows), "traffic")


def store_methods(lang: str, prefix: str, amount: int, back: str) -> dict:
    return kb([btn("💳 " + t(lang, "method.yookassa", rub=amount), f"{prefix}:y")],
              [btn("₿ " + t(lang, "method.cryptobot", rub=amount), f"{prefix}:c")],
              [btn("🚀 " + t(lang, "method.xrocket", rub=amount), f"{prefix}:x")],
              back_row(lang, back))


def store_error(exc: ApiError, lang: str) -> str:
    if exc.code == "unavailable":
        return t(lang, "store.err.unavailable")
    if exc.code == "out_of_stock":
        return t(lang, "store.err.out_of_stock")
    if exc.code == "provider_error":
        return t(lang, "pay.error")
    if exc.code in ("vendor_error", "price_unavailable"):
        return t(lang, "store.err.vendor")
    return t(lang, "store.err.generic", code=exc.code)


def screen_store_confirm(ctx: Ctx, draft: dict, back: str) -> View:
    """Price the draft with the store's own validation and offer the payment methods."""
    lang = ctx.lang
    product = draft["product"]
    params = {k: v for k, v in draft.items() if k != "product"}
    photo = store_photo(product) if product in ("dc", "isp", "traffic") else "store"
    try:
        clean, amount, _ = store.validate(ctx.db, store_owner(ctx.db, ctx.user), product, params)
    except ApiError as exc:
        return View(store_error(exc, lang), kb(back_row(lang, back)), photo)
    update_state(ctx.db, ctx.user, draft=draft, await_=None)
    title = store_title(lang, product, {**params, **{k: v for k, v in clean.items() if v is not None}})
    return View(t(lang, "store.confirm", title=esc(title), rub=amount), store_methods(lang, "sm", amount, back), photo)


def finish_store_order(ctx: Ctx, draft: dict, method: str) -> View:
    db, user, lang = ctx.db, ctx.user, ctx.lang
    product = draft.get("product")
    params = {k: v for k, v in draft.items() if k != "product"}
    photo = store_photo(product) if product in ("dc", "isp", "traffic") else "store"
    try:
        order = store.create_order(db, store_owner(db, user), product, params, method,
                                   return_to=deep_link("s_" + secrets.token_hex(4)))
    except ApiError as exc:
        return View(store_error(exc, lang), kb(back_row(lang, "m:store")), photo)
    order.tg_chat_id = ctx.chat_id
    db.commit()
    clear_dialog(db, user)
    title = store_title(lang, product, json.loads(order.params or "{}"))
    return payment_view(lang, title, order.amount_rub, t(lang, "pay.what.proxy"), order.pay_url, f"schk:{order.token}", photo)


def check_store_order(ctx: Ctx, token: str) -> View:
    db, lang = ctx.db, ctx.lang
    order = db.scalar(select(StoreOrder).where(StoreOrder.token == token))
    if order is None or order.tg_chat_id != ctx.chat_id:
        return View(t(lang, "pay.closed"), kb(home_row(lang)), "store")
    if order.status == "pending":
        store.check_payment(db, order)
    if order.status == "paid":
        return View(t(lang, "pay.paid.proxy"), kb([btn("📋 " + t(lang, "me.proxies"), "me:px")], home_row(lang)), "store")
    if order.status == "pending":
        title = store_title(lang, order.product, json.loads(order.params or "{}"))
        pay_url = ctx.pay_url_from_message()
        if pay_url:
            return payment_view(lang, title, order.amount_rub, t(lang, "pay.what.proxy"), pay_url, f"schk:{token}", "store",
                                note=t(lang, "pay.pending"))
        return View(t(lang, "pay.pending"), kb([btn("🔄 " + t(lang, "pay.check"), f"schk:{token}")], home_row(lang)), "store")
    return View(t(lang, "pay.closed"), kb(home_row(lang)), "store")


# ---------------------------------------------------------------------------
# My proxies
# ---------------------------------------------------------------------------

def proxy_kind_text(p: StoreProxy, lang: str) -> str:
    if p.kind == "traffic":
        return t(lang, "px.kind.traffic", type=t(lang, "tr." + (p.ptype or "mobile")), gb=p.gb_total)
    return t(lang, "px.kind." + p.kind)


def user_proxies(db: Session, user: TgUser) -> list[StoreProxy]:
    return db.scalars(select(StoreProxy).where(StoreProxy.license_key.in_(owner_keys(user)),
                                               StoreProxy.status.in_(("provisioning", "active", "exhausted", "expired")))
                      .order_by(StoreProxy.id.desc())).all()


def screen_proxies(ctx: Ctx) -> View:
    lang = ctx.lang
    items = user_proxies(ctx.db, ctx.user)
    if not items:
        return View(t(lang, "px.none"), kb([btn("🌍 " + t(lang, "menu.store"), "m:store")], back_row(lang, "m:me")), "cabinet")
    rows = []
    for p in items[:30]:
        status = t(lang, "px.status." + p.status) if p.status in ("provisioning", "expired", "exhausted") else ""
        rows.append([btn(t(lang, "px.item", flag=flag(p.country_code), country=country_name(p.country_code, lang),
                           kind=proxy_kind_text(p, lang), status=status), f"px:{p.id}")])
    rows.append([btn("🌐 " + t(lang, "me.web"), "me:web"), btn("‹ " + t(lang, "back"), "m:me")])
    return View(t(lang, "px.list"), kb(*rows), "cabinet")


def own_proxy(db: Session, user: TgUser, pid: int) -> StoreProxy | None:
    p = db.get(StoreProxy, pid)
    if p is None or p.license_key not in owner_keys(user):
        return None
    return p


def screen_proxy(ctx: Ctx, p: StoreProxy, note: str = "") -> View:
    db, lang = ctx.db, ctx.lang
    view = store.proxy_view(p)
    name = country_name(p.country_code, lang)
    title = proxy_kind_text(p, lang)
    if p.status == "provisioning":
        return View(t(lang, "px.card.pending", flag=flag(p.country_code), country=esc(name), title=esc(title)),
                    kb(back_row(lang, "me:px")), "cabinet")
    extra = ""
    if view["expires_at"]:
        extra += t(lang, "px.expires", date=date_text(p.expires_at, lang))
    if p.kind == "traffic":
        extra += t(lang, "px.traffic", used=view["gb_used"], total=view["gb_total"])
        if p.rotation:
            extra += t(lang, "px.rotation", rotation=t(lang, "rot." + p.rotation) + (f" {p.ttl} min" if p.rotation == "interval" and p.ttl else ""))
    if note:
        extra += "\n\n" + note
    text = t(lang, "px.card", flag=flag(p.country_code), country=esc(name), title=esc(title), host=esc(view["host"]),
             port=view["port"], login=esc(view["login"]), password=esc(view["password"]), extra=extra)
    rows = []
    if view["can_renew"]:
        months = store._months_of(db, p)
        rub_total = store_pricing.isp_price_rub(months) if p.kind == "isp" else store_pricing.dc_price_rub(months)
        rows.append([btn("🔁 " + t(lang, "px.renew.isp", n=months, rub=rub_total), f"pxr:{p.id}")])
    action = []
    if view["can_topup"]:
        action.append(btn("➕ " + t(lang, "px.topup"), f"pxt:{p.id}"))
    if view["can_refresh_ip"]:
        action.append(btn("🔄 " + t(lang, "px.refresh"), f"pxi:{p.id}"))
    rows.append(action)
    rows.append(back_row(lang, "me:px"))
    return View(text, kb(*rows), "cabinet")


def screen_topup(lang: str, p: StoreProxy) -> View:
    try:
        per_gb = store_pricing.gb_price_rub(p.ptype)
    except store_pricing.PriceError:
        return View(t(lang, "store.err.vendor"), kb(back_row(lang, f"px:{p.id}")), "traffic")
    rows = [[btn(t(lang, "gb.n", n=n, rub=store_pricing.traffic_price_rub(p.ptype, n)), f"pxtg:{p.id}:{n}")] for n in GB_OPTIONS]
    rows.append([btn(t(lang, "gb.other"), f"pxtg:{p.id}:other")])
    rows.append(back_row(lang, f"px:{p.id}"))
    text = t(lang, "px.topup.title", flag=flag(p.country_code), country=esc(country_name(p.country_code, lang)),
             type=t(lang, "tr." + p.ptype)) + f"\n{int(round(per_gb))} " + ("RUB/GB" if lang == "en" else "₽/ГБ")
    return View(text, kb(*rows), "traffic")


def screen_gb(ctx: Ctx, draft: dict) -> View:
    lang = ctx.lang
    ptype = draft.get("type", "mobile")
    try:
        per_gb = store_pricing.gb_price_rub(ptype)
    except store_pricing.PriceError:
        return View(t(lang, "store.err.vendor"), kb(back_row(lang, "m:store")), "traffic")
    rows = [[btn(t(lang, "gb.n", n=n, rub=store_pricing.traffic_price_rub(ptype, n)), f"sg:{n}")] for n in GB_OPTIONS]
    rows.append([btn(t(lang, "gb.other"), "sg:other")])
    rows.append(back_row(lang, f"sc:tr:{draft.get('country', '')}"))
    rot = t(lang, "rot." + draft.get("rotation", "static"))
    if draft.get("rotation") == "interval" and draft.get("ttl"):
        rot += f" {draft['ttl']} " + ("min" if lang == "en" else "мин")
    text = t(lang, "store.tr.gb", type=t(lang, "tr." + ptype), flag=flag(draft.get("country", "")),
             country=esc(country_name(draft.get("country", ""), lang)), rotation=rot, price=int(round(per_gb)))
    return View(text, kb(*rows), "traffic")


# ---------------------------------------------------------------------------
# Update handling
# ---------------------------------------------------------------------------

def handle_update(db: Session, update: dict) -> list[dict]:
    try:
        if isinstance(update.get("pre_checkout_query"), dict):
            return [stars.handle_update(db, update)]
        if isinstance(update.get("my_chat_member"), dict):
            return _chat_member(db, update["my_chat_member"])
        if isinstance(update.get("callback_query"), dict):
            return _callback(db, update["callback_query"])
        m = update.get("message")
        if not isinstance(m, dict):
            return []
        if isinstance(m.get("successful_payment"), dict):
            reply = stars.handle_update(db, update)
            return [reply] if reply else []
        if (m.get("chat") or {}).get("type") != "private":
            return []
        return _message(db, m)
    except ApiError as exc:
        chat_id = ((update.get("message") or {}).get("chat") or {}).get("id") or \
            (((update.get("callback_query") or {}).get("message") or {}).get("chat") or {}).get("id")
        logger.warning("bot update %s: api error %s", update.get("update_id"), exc.code)
        return [msg(chat_id, t("ru", "store.err.generic", code=exc.code))] if chat_id else []


def _chat_member(db: Session, ev: dict) -> list[dict]:
    chat = ev.get("chat") or {}
    status = ((ev.get("new_chat_member") or {}).get("status") or "")
    if chat.get("type") == "private" and chat.get("id"):
        user = db.get(TgUser, chat["id"])
        if user is not None:
            user.blocked = status in ("kicked", "left")
            db.commit()
    return []


def _message(db: Session, m: dict) -> list[dict]:
    chat_id = m["chat"]["id"]
    tg_from = m.get("from") or {}
    is_new = db.get(TgUser, chat_id) is None
    user = get_user(db, chat_id, tg_from)
    ctx = Ctx(db, user, chat_id)
    lang = ctx.lang
    text = (m.get("text") or "").strip()
    cmd = text.split()[0].lower() if text.startswith("/") else ""
    if cmd == "/start":
        return _start(ctx, text[6:].strip(), is_new)
    if cmd and cmd != "/lang":
        clear_dialog(db, user)
    if cmd in ("/buy", "/key", "/plans"):
        return render(ctx, screen_plans(lang))
    if cmd in ("/proxy", "/proxies", "/store", "/shop"):
        return render(ctx, screen_store(lang))
    if cmd in ("/me", "/cabinet", "/account"):
        return render(ctx, screen_me(lang, user))
    if cmd in ("/download", "/skachat", "/dl"):
        return render(ctx, screen_download(lang))
    if cmd in ("/help", "/faq"):
        return render(ctx, screen_help(lang))
    if cmd == "/lang":
        user.lang = "en" if lang == "ru" else "ru"
        db.commit()
        ctx.lang = user.lang
        return render(ctx, screen_home(user.lang, True))
    if cmd == "/stars":
        return render(ctx, screen_stars_help(lang))
    if cmd in ("/paysupport", "/support"):
        return render(ctx, screen_support(lang))
    if cmd == "/terms":
        return render(ctx, View(t(lang, "terms"), kb(home_row(lang)), "help"))
    if cmd == "/menu":
        return render(ctx, screen_home(lang, False))
    if cmd:
        return render(ctx, View(t(lang, "unknown"), menu_kb(lang)))
    return _text_input(ctx, text)


def _start(ctx: Ctx, arg: str, is_new: bool) -> list[dict]:
    db, user, chat_id, lang = ctx.db, ctx.user, ctx.chat_id, ctx.lang
    clear_dialog(db, user)
    if arg.startswith("o_"):
        return render(ctx, check_license_order(ctx, arg[2:]))
    if arg.startswith("s_"):
        # back from a store payment page: the hooks deliver the proxy, show the cabinet
        return render(ctx, screen_me(lang, user))
    if arg in ("buy", "key", "plans"):
        return render(ctx, screen_plans(lang))
    if arg in ("proxy", "store", "shop"):
        return render(ctx, screen_store(lang))
    if arg in ("download", "skachat"):
        return render(ctx, screen_download(lang))
    article = None
    if arg.startswith("art_"):
        article = arg[4:]
    elif arg.lower() in articles.ALIASES:
        article = arg.lower()
    if article and articles.get(article) is not None:
        if is_new or not user.source:
            user.source = re.sub(r"[^A-Za-z0-9_.:-]", "", arg)[:64] or None
            db.commit()
        return render(ctx, screen_article(lang, article, 0))
    if arg and re.fullmatch(r"[A-Za-z0-9_-]{32}", arg):
        # a Stars order started on the website (success.html link)
        order = db.scalar(select(Order).where(Order.token == arg, Order.method == stars.METHOD))
        if order is not None:
            if not order.tg_chat_id:
                order.tg_chat_id = chat_id
                db.commit()
            return [stars._start_order(db, chat_id, arg, lang != "en")]
    if arg and (is_new or not user.source):
        user.source = re.sub(r"[^A-Za-z0-9_.:-]", "", arg)[:64] or None
        db.commit()
    return render(ctx, screen_home(lang, is_new))


def _text_input(ctx: Ctx, text: str) -> list[dict]:
    db, user, lang = ctx.db, ctx.user, ctx.lang
    st = state(user)
    waiting = st.get("await_")
    if waiting == "email":
        if not EMAIL_RE.match(text) or len(text) > 254:
            return render(ctx, View(t(lang, "email.bad"), kb([btn(t(lang, "email.none"), "em:skip")], [btn(t(lang, "cancel"), "m:plans")]), "plans"))
        user.email = text.lower()
        buy = dict(st.get("buy") or {})
        buy["email"] = text.lower()
        db.commit()
        view, extra = finish_license_order(ctx, buy)
        return render(ctx, view) + extra
    if waiting == "email_set":
        if not EMAIL_RE.match(text) or len(text) > 254:
            return render(ctx, View(t(lang, "email.bad"), kb([btn(t(lang, "cancel"), "m:me")]), "cabinet"))
        user.email = text.lower()
        clear_dialog(db, user)
        return render(ctx, screen_me(lang, user, t(lang, "email.set.ok", email=esc(user.email))))
    if waiting == "key":
        key = normalize_key(text)
        lic = db.scalar(select(License).where(License.key == key)) if key else None
        if lic is None:
            return render(ctx, View(t(lang, "key.link.bad"), kb([btn(t(lang, "cancel"), "m:me")]), "cabinet"))
        if lic.revoked:
            return render(ctx, View(t(lang, "key.link.revoked"), kb(back_row(lang, "m:me")), "cabinet"))
        user.license_key = lic.key
        clear_dialog(db, user)
        return render(ctx, screen_me(lang, user, t(lang, "key.link.ok", key=lic.key)))
    if waiting in ("gb", "gb_top"):
        lo, hi = settings.STORE_MIN_GB, settings.STORE_MAX_GB
        if not text.isdigit() or not lo <= int(text) <= hi:
            return render(ctx, View(t(lang, "gb.bad", min=lo, max=hi), kb([btn(t(lang, "cancel"), "m:store")]), "traffic"))
        draft = dict(st.get("draft") or {})
        draft["gb"] = int(text)
        back = "s:tr" if waiting == "gb" else f"px:{draft.get('proxy_id')}"
        return render(ctx, screen_store_confirm(ctx, draft, back))
    # a bare key pasted into the chat links it
    key = normalize_key(text)
    if key and db.scalar(select(License.id).where(License.key == key)) is not None:
        update_state(db, user, await_="key")
        return _text_input(ctx, text)
    return render(ctx, View(t(lang, "unknown"), menu_kb(lang)))


def _callback(db: Session, cq: dict) -> list[dict]:
    data = cq.get("data") or ""
    tg_from = cq.get("from") or {}
    chat_id = ((cq.get("message") or {}).get("chat") or {}).get("id") or tg_from.get("id")
    if not chat_id:
        return []
    ack = {"method": "answerCallbackQuery", "callback_query_id": cq.get("id")}
    # Stars buttons made by app.stars (plan buttons of old messages, renewals from reminders, "how to get stars")
    if data == "howstars" or data.startswith("buy:") or data.startswith("ren:"):
        reply = stars.handle_update(db, {"callback_query": cq})
        return [reply] if reply else []
    user = get_user(db, chat_id, tg_from)
    ctx = Ctx(db, user, chat_id, cq)
    parts = data.split(":")
    try:
        result = _dispatch(ctx, parts[0], parts)
    except ApiError as exc:
        result = View(store_error(exc, ctx.lang), kb(home_row(ctx.lang)))
    if isinstance(result, View):
        return [ack] + render(ctx, result)
    if isinstance(result, tuple):
        view, extra = result
        return [ack] + render(ctx, view) + extra
    return [ack] + (result or [])


def _dispatch(ctx: Ctx, head: str, parts: list[str]):
    db, user, lang = ctx.db, ctx.user, ctx.lang
    # menu
    if head == "m":
        where = parts[1] if len(parts) > 1 else "home"
        if where == "lang":
            user.lang = "en" if lang == "ru" else "ru"
            db.commit()
            ctx.lang = user.lang
            return screen_home(user.lang, True)
        clear_dialog(db, user)
        if where == "about":
            return screen_about(lang)
        if where == "dl":
            return screen_download(lang)
        if where == "plans":
            return screen_plans(lang)
        if where == "store":
            return screen_store(lang)
        if where == "me":
            return screen_me(lang, user)
        if where == "help":
            return screen_help(lang)
        return screen_home(lang, False)

    if head == "a" and len(parts) >= 2:
        if parts[1] == "list":
            return screen_articles(lang)
        page = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
        return screen_article(lang, parts[1], page)

    if head == "h":
        if parts[1:] == ["sup"]:
            return screen_support(lang)
        if parts[1:] == ["stars"]:
            return screen_stars_help(lang)
        return screen_help(lang)

    # new key: plan -> devices -> method -> email -> order
    if head == "p" and len(parts) == 2:
        plan = get_public_plan(parts[1])
        return screen_devices(lang, plan) if plan else screen_plans(lang)
    if head == "pd" and len(parts) == 3 and parts[2].isdigit():
        plan = get_public_plan(parts[1])
        devices = int(parts[2])
        if plan is None or not pricing.valid_devices(devices):
            return screen_plans(lang)
        return screen_methods(lang, plan, devices)
    if head == "pm" and len(parts) == 4 and parts[2].isdigit() and parts[3] in METHOD_CODES:
        plan = get_public_plan(parts[1])
        devices = int(parts[2])
        if plan is None or not pricing.valid_devices(devices):
            return screen_plans(lang)
        return ask_email(ctx, {"kind": "new", "plan": plan.id, "devices": devices, "method": METHOD_CODES[parts[3]]})
    if head == "em":
        buy = dict(state(user).get("buy") or {})
        if not buy:
            return screen_plans(lang)
        if parts[1:] == ["use"] and user.email:
            buy["email"] = user.email
        return finish_license_order(ctx, buy)

    # keys: card, link, renewal, devices
    if head in ("kc", "kl", "rn", "rp", "rm", "ad", "an", "am") and len(parts) >= 2 and parts[1].isdigit():
        lic = own_license(db, user, int(parts[1]))
        if lic is None:
            return screen_keys(db, lang, user)
        if head == "kc":
            return screen_key(lang, user, lic)
        if head == "kl":
            user.license_key = lic.key
            db.commit()
            return screen_key(lang, user, lic, t(lang, "key.link.ok", key=lic.key))
        if head == "rn":
            return screen_renew(lang, lic)
        if head == "rp" and len(parts) == 3:
            plan = get_public_plan(parts[2])
            return screen_renew_methods(lang, lic, plan) if plan else screen_renew(lang, lic)
        if head == "rm" and len(parts) == 4 and parts[3] in METHOD_CODES:
            plan = get_public_plan(parts[2])
            if plan is None:
                return screen_renew(lang, lic)
            return finish_license_order(ctx, {"kind": "renew", "plan": plan.id, "lic_id": lic.id, "method": METHOD_CODES[parts[3]]})
        if head == "ad":
            return screen_add(lang, lic)
        if head == "an" and len(parts) == 3 and parts[2].isdigit():
            count = int(parts[2])
            if count < 1 or lic.max_devices() + count > pricing.MAX_TOTAL_DEVICES or lic.is_expired():
                return screen_add(lang, lic)
            return screen_add_methods(lang, lic, count)
        if head == "am" and len(parts) == 4 and parts[2].isdigit() and parts[3] in METHOD_CODES:
            count = int(parts[2])
            if count < 1 or lic.max_devices() + count > pricing.MAX_TOTAL_DEVICES or lic.is_expired():
                return screen_add(lang, lic)
            return finish_license_order(ctx, {"kind": "add", "lic_id": lic.id, "count": count, "method": METHOD_CODES[parts[3]]})
        return screen_key(lang, user, lic)

    if head == "chk" and len(parts) == 2:
        return check_license_order(ctx, parts[1])
    if head == "schk" and len(parts) == 2:
        return check_store_order(ctx, parts[1])

    # account
    if head == "me":
        what = parts[1] if len(parts) > 1 else ""
        if what == "keys":
            return screen_keys(db, lang, user)
        if what == "px":
            return screen_proxies(ctx)
        if what == "link":
            update_state(db, user, await_="key")
            return View(t(lang, "key.link.ask"), kb([btn(t(lang, "cancel"), "m:me")]), "cabinet")
        if what == "unlink":
            user.license_key = None
            db.commit()
            return screen_me(lang, user, t(lang, "key.unlinked"))
        if what == "web":
            return View(t(lang, "px.web.title", url=web_cabinet_url(user)),
                        kb([url_btn("🌐 " + t(lang, "me.web"), web_cabinet_url(user))], back_row(lang, "m:me")), "cabinet")
        if what == "email":
            update_state(db, user, await_="email_set")
            return View(t(lang, "email.set.ask"), kb([btn(t(lang, "cancel"), "m:me")]), "cabinet")
        return screen_me(lang, user)

    # store
    if head == "s" and len(parts) == 2:
        if parts[1] == "tr":
            update_state(db, user, draft={"product": "traffic"}, await_=None)
            return screen_traffic_types(lang)
        return screen_store_countries(ctx, parts[1], 0)
    if head == "sp" and len(parts) == 3 and parts[2].isdigit():
        return screen_store_countries(ctx, parts[1], int(parts[2]))
    if head == "stt" and len(parts) == 2 and parts[1] in TR_TYPES:
        update_state(db, user, draft={"product": "traffic", "type": parts[1]}, await_=None)
        return screen_store_countries(ctx, "tr", 0)
    if head == "sc" and len(parts) == 3:
        product, code = parts[1], parts[2].upper()
        draft = state(user).get("draft") or {}
        if product in ("dc", "isp"):
            update_state(db, user, draft={"product": product, "country": code})
            cat = catalog().get(product) or {}
            terms = [term for term in cat.get("terms", []) if code in term.get("countries", [])]
            if product == "dc" and not terms:  # a server before terms: one month at the catalog price
                return screen_store_confirm(ctx, {"product": "dc", "country": code, "months": 1}, "s:dc")
            rows = [[btn(t(lang, "store.isp.term.n", n=term["months"], rub=term["price_rub"], month=term["price_rub_month"]),
                         f"st:{term['months']}")] for term in terms]
            rows.append(back_row(lang, f"s:{product}"))
            return View(t(lang, f"store.{product}.term", flag=flag(code), country=esc(country_name(code, lang))), kb(*rows), product)
        if product == "tr":
            if draft.get("type") not in TR_TYPES:
                return screen_traffic_types(lang)
            draft = {"product": "traffic", "type": draft["type"], "country": code}
            update_state(db, user, draft=draft)
            rows = [[btn(t(lang, "rot.static"), "sr:static")], [btn(t(lang, "rot.interval"), "sr:interval")],
                    [btn(t(lang, "rot.request"), "sr:request")], back_row(lang, f"stt:{draft['type']}")]
            return View(t(lang, "store.tr.rotation", type=t(lang, "tr." + draft["type"]), flag=flag(code),
                          country=esc(country_name(code, lang))), kb(*rows), "traffic")
        return screen_store(lang)
    if head == "st" and len(parts) == 2 and parts[1].isdigit():
        draft = dict(state(user).get("draft") or {})
        if draft.get("product") not in ("dc", "isp") or not draft.get("country"):
            return screen_store(lang)
        draft["months"] = int(parts[1])
        return screen_store_confirm(ctx, draft, f"sc:{draft['product']}:{draft['country']}")
    if head == "sr" and len(parts) == 2 and parts[1] in store.ROTATIONS:
        draft = dict(state(user).get("draft") or {})
        if draft.get("product") != "traffic" or not draft.get("country"):
            return screen_store(lang)
        draft["rotation"] = parts[1]
        draft.pop("ttl", None)
        update_state(db, user, draft=draft)
        if parts[1] == "interval":
            rows = [[btn(t(lang, "ttl.n", n=n), f"sl:{n}") for n in TTL_OPTIONS[i:i + 3]] for i in range(0, len(TTL_OPTIONS), 3)]
            rows.append(back_row(lang, f"sc:tr:{draft['country']}"))
            return View(t(lang, "store.tr.ttl"), kb(*rows), "traffic")
        return screen_gb(ctx, draft)
    if head == "sl" and len(parts) == 2 and parts[1].isdigit():
        draft = dict(state(user).get("draft") or {})
        if draft.get("product") != "traffic":
            return screen_store(lang)
        draft["ttl"] = int(parts[1])
        update_state(db, user, draft=draft)
        return screen_gb(ctx, draft)
    if head == "sg" and len(parts) == 2:
        draft = dict(state(user).get("draft") or {})
        if draft.get("product") != "traffic":
            return screen_store(lang)
        if parts[1] == "other":
            update_state(db, user, await_="gb")
            return View(t(lang, "gb.ask", min=settings.STORE_MIN_GB, max=settings.STORE_MAX_GB), kb([btn(t(lang, "cancel"), "m:store")]), "traffic")
        if parts[1].isdigit():
            draft["gb"] = int(parts[1])
            return screen_store_confirm(ctx, draft, f"sr:{draft.get('rotation', 'static')}")
        return screen_store(lang)
    if head == "sm" and len(parts) == 2 and parts[1] in ("y", "c", "x"):
        draft = state(user).get("draft") or {}
        if not draft.get("product"):
            return screen_store(lang)
        return finish_store_order(ctx, draft, METHOD_CODES[parts[1]])

    # my proxies
    if head in ("px", "pxr", "pxt", "pxtg", "pxi") and len(parts) >= 2 and parts[1].isdigit():
        p = own_proxy(db, user, int(parts[1]))
        if p is None:
            return screen_proxies(ctx)
        if head == "px":
            return screen_proxy(ctx, p)
        if head == "pxr":
            return screen_store_confirm(ctx, {"product": "dc_renew", "proxy_id": p.id}, f"px:{p.id}")
        if head == "pxt":
            update_state(db, user, draft={"product": "topup", "proxy_id": p.id}, await_=None)
            return screen_topup(lang, p)
        if head == "pxtg" and len(parts) == 3:
            draft = {"product": "topup", "proxy_id": p.id}
            if parts[2] == "other":
                update_state(db, user, draft=draft, await_="gb_top")
                return View(t(lang, "gb.ask", min=settings.STORE_MIN_GB, max=settings.STORE_MAX_GB), kb([btn(t(lang, "cancel"), f"px:{p.id}")]), "traffic")
            if parts[2].isdigit():
                draft["gb"] = int(parts[2])
                return screen_store_confirm(ctx, draft, f"pxt:{p.id}")
            return screen_topup(lang, p)
        if head == "pxi":
            try:
                store.refresh_ip(db, store_owner_for(db, user, p), p.id)
                note = t(lang, "px.refresh.ok")
            except ApiError as exc:
                note = t(lang, "px.refresh.often") if exc.code == "too_often" else store_error(exc, lang)
            return screen_proxy(ctx, p, note)
    return None


def store_owner_for(db: Session, user: TgUser, p: StoreProxy):
    """The owner object whose .key matches this proxy (a linked key or the bot's cabinet)."""
    if p.license_key == user.cabinet:
        return store.WebOwner(user.cabinet)
    lic = db.scalar(select(License).where(License.key == p.license_key))
    return lic if lic is not None else store.WebOwner(p.license_key)


# ---------------------------------------------------------------------------
# Polling
# ---------------------------------------------------------------------------

ALLOWED_UPDATES = ["message", "callback_query", "pre_checkout_query", "my_chat_member"]


def poller(stop: threading.Event) -> None:
    """Long polling: Telegram cannot open connections to this server, so the bot fetches its updates
    through TELEGRAM_PROXY and answers with the same kept-alive connection."""
    from .. import db as dbmod
    from . import api

    offset = None
    http = None
    webhook_dropped = False
    while not stop.is_set():
        try:
            if http is None:
                http = api.client(45)
            if not webhook_dropped:
                http.post(api.base() + "deleteWebhook", json={"drop_pending_updates": False})
                webhook_dropped = True
            params = {"timeout": 25, "allowed_updates": ALLOWED_UPDATES}
            if offset is not None:
                params["offset"] = offset
            data = http.post(api.base() + "getUpdates", json=params).json()
            if not data.get("ok"):
                logger.warning("bot getUpdates: %s", data.get("description"))
                stop.wait(5)
                continue
            for update in data.get("result") or []:
                with dbmod.SessionLocal() as session:
                    try:
                        calls = handle_update(session, update)
                    except Exception:  # noqa: BLE001
                        session.rollback()
                        logger.exception("bot update %s failed", update.get("update_id"))
                        if isinstance((update.get("message") or {}).get("successful_payment"), dict):
                            raise  # keep the offset: the paid update comes again on the next call
                        calls = []
                    if calls:
                        results = api.send(calls, http)
                        try:
                            remember_live_message(session, calls, results)
                        except Exception as exc:  # noqa: BLE001
                            logger.warning("bot: live message not remembered: %s", exc)
                offset = update["update_id"] + 1
        except Exception as exc:  # noqa: BLE001
            logger.warning("bot poller: %s", exc)
            if http is not None:
                http.close()
                http = None
            stop.wait(3)
    if http is not None:
        http.close()


COMMANDS_RU = [("start", "Главное меню"), ("buy", "Купить ключ"), ("proxy", "Купить прокси"), ("me", "Мой кабинет"),
               ("download", "Скачать программу"), ("help", "Помощь"), ("lang", "English"), ("stars", "Как пополнить Stars"),
               ("paysupport", "Поддержка по оплате"), ("terms", "Оферта")]
COMMANDS_EN = [("start", "Main menu"), ("buy", "Buy a key"), ("proxy", "Buy proxies"), ("me", "My account"),
               ("download", "Download the app"), ("help", "Help"), ("lang", "Русский"), ("stars", "How to top up Stars"),
               ("paysupport", "Payment support"), ("terms", "Terms")]
DESCRIPTION_RU = ("ProxyBridge: программа для настройки прокси на Windows и Mac, аналог Proxifier. Есть версии для Android и "
                  "iPhone. Весь компьютер или отдельные программы через прокси, HTTP и SOCKS5.\n\n"
                  "Здесь же можно купить хорошие прокси: выделенные IPv4, резидентские и мобильные, 70+ стран. "
                  "Купленный прокси сразу появляется в программе: всё в одном интерфейсе. Ключ и прокси приходят в чат.")
DESCRIPTION_EN = ("ProxyBridge: an app that sets up proxies on Windows and Mac, a Proxifier alternative, with Android and "
                  "iPhone versions. The whole computer or single programs through a proxy, HTTP and SOCKS5.\n\n"
                  "Buy good proxies right here: dedicated IPv4, residential and mobile, 70+ countries. A bought proxy "
                  "appears in the app at once, everything in one interface. Keys and proxies arrive in the chat.")
SHORT_RU = "Настройка прокси на Windows и Mac (аналог Proxifier) и покупка прокси. Всё в одном интерфейсе."
SHORT_EN = "Proxy setup on Windows and Mac (a Proxifier alternative) and a proxy store. All in one interface."


def setup_profile() -> list[dict]:
    """Commands, name and descriptions of the bot (idempotent, run once after a deploy)."""
    from . import api
    calls = [
        {"method": "setMyName", "name": "ProxyBridge"},
        {"method": "setMyCommands", "commands": [{"command": c, "description": d} for c, d in COMMANDS_RU]},
        {"method": "setMyCommands", "language_code": "ru", "commands": [{"command": c, "description": d} for c, d in COMMANDS_RU]},
        {"method": "setMyCommands", "language_code": "en", "commands": [{"command": c, "description": d} for c, d in COMMANDS_EN]},
        {"method": "setMyDescription", "description": DESCRIPTION_RU},
        {"method": "setMyDescription", "language_code": "en", "description": DESCRIPTION_EN},
        {"method": "setMyShortDescription", "short_description": SHORT_RU},
        {"method": "setMyShortDescription", "language_code": "en", "short_description": SHORT_EN},
    ]
    return api.send(calls)
