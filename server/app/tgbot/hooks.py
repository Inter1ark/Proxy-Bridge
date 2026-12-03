"""Messages the bot sends when something happens outside a Telegram update: a key order paid
(found by the order poller or a webhook), a store order paid, a proxy issued or failed.
Called from app.orders and app.store.service; everything is best effort and sent in the background."""

import json
import logging

from sqlalchemy import select

from .. import db as dbmod
from ..models import License, Order, StoreOrder, StoreProxy, TgUser
from ..plans import get_plan
from . import api
from .bot import country_name, date_text, esc, flag, msg, plan_name, store_title, web_cabinet_url
from .texts import t

logger = logging.getLogger("proxybridge.tgbot")


def _lang_and_user(chat_id: int) -> tuple[str, TgUser | None]:
    with dbmod.SessionLocal() as session:
        user = session.get(TgUser, chat_id)
        if user is None:
            return "ru", None
        session.expunge(user)
        return user.lang or "ru", user


def order_paid(order: Order, lic: License) -> None:
    """A key, renewal or devices order made in the bot is paid (not a Stars one: app.stars answers those)."""
    chat_id = order.tg_chat_id
    if not chat_id or order.method == "stars" or not api.enabled():
        return
    lang, _ = _lang_and_user(chat_id)
    plan = get_plan(order.plan_id)
    name = plan_name(plan, lang) if plan else esc(order.plan_id)
    if order.add_devices:
        text = t(lang, "key.devices", key=lic.key, added=order.add_devices, devices=lic.max_devices())
    elif order.renew_key:
        end = t(lang, "me.key.lifetime") if lic.expires_at is None else t(lang, "me.key.until", date=date_text(lic.expires_at, lang))
        text = t(lang, "key.renewed", key=lic.key, end=end)
    else:
        text = t(lang, "key.issued", key=lic.key, plan=name, devices=lic.max_devices())
    api.send_later([msg(chat_id, text)])


def store_event(order: StoreOrder, event: str, proxy: StoreProxy | None = None) -> None:
    chat_id = order.tg_chat_id
    if not chat_id or not api.enabled():
        return
    lang, user = _lang_and_user(chat_id)
    params = json.loads(order.params or "{}")
    if event == "paid":
        text = t(lang, "store.paid")
    elif event == "done":
        text = _ready_text(order, proxy, params, lang, user)
    elif event == "failed":
        refund = t(lang, "store.failed.refunded") if order.refunded else t(lang, "store.failed.manual")
        text = t(lang, "store.failed", id=order.id, refund=refund)
    elif event == "manual":
        text = t(lang, "store.manual", id=order.id)
    else:
        return
    api.send_later([msg(chat_id, text)])


def _ready_text(order: StoreOrder, p: StoreProxy | None, params: dict, lang: str, user: TgUser | None) -> str:
    if p is None:
        with dbmod.SessionLocal() as session:
            p = session.get(StoreProxy, order.proxy_id) if order.proxy_id else None
            if p is not None:
                session.expunge(p)
    if p is None:
        return t(lang, "store.paid")
    if order.product == "dc_renew":
        return t(lang, "store.renewed", host=esc(p.host), port=p.port, date=date_text(p.expires_at, lang) if p.expires_at else "")
    if order.product == "topup":
        return t(lang, "store.topup", host=esc(p.host), port=p.port, gb=params.get("gb"))
    tail = ""
    if p.expires_at:
        tail += t(lang, "store.ready.expires", date=date_text(p.expires_at, lang))
    if p.kind == "traffic":
        tail += t(lang, "store.ready.gb", gb=p.gb_total)
    if user is not None and p.license_key != user.cabinet:
        tail += t(lang, "store.ready.inapp")
    if user is not None:
        tail += t(lang, "store.ready.web", url=web_cabinet_url(user))
    title = store_title(lang, order.product, params)
    return t(lang, "store.ready", flag=flag(p.country_code), country=esc(country_name(p.country_code, lang)), title=esc(title),
             host=esc(p.host), port=p.port, login=esc(p.login), password=esc(p.password), tail=tail)


def user_count() -> int:
    with dbmod.SessionLocal() as session:
        return session.scalar(select(TgUser.chat_id).count()) or 0
