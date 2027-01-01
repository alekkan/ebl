"""Проверка разбора постов ботом на локальном стенде: время, компания, баня, УУ, ответы только на отметку.

Telegram на стенде — заглушка tests/stub.py (отвечает как настоящий, без интернета); проверяем черновик в bot_sessions и базу.
Перед запуском: supabase start && supabase db reset && supabase functions serve --env-file supabase/functions/.env
Запуск: python3 tests/test_bot.py
"""
import json, re, time
from concurrent.futures import ThreadPoolExecutor
from local import API, KEY, TELEGRAM, WEBHOOK_SECRET, check, now, req, sql

CHAT, ME = -1001234567890, 900
sql("delete from bot_sessions")
sql(f"delete from player_accounts where tg_id in ({ME}, 901)")
sql(f"insert into player_accounts (player_id, tg_id, tg_username) select id, {ME}, 'lekha_tg' from players where nick='Леха'")
sql("insert into player_accounts (player_id, tg_id, tg_username) select id, 901, 'den_tg' from players where nick='Ден'")


def post(text, mid, who=ME, chat=CHAT, chat_type="supergroup"):
    ents = [{"type": "mention" if m.group()[0] == "@" else "hashtag", "offset": m.start(), "length": len(m.group())} for m in re.finditer(r"[@#]\w+", text)]
    update = {"update_id": mid, "message": {"message_id": mid, "date": now(), "chat": {"id": chat, "type": chat_type},
              "from": {"id": who, "is_bot": False, "first_name": "Alexey"}, "text": text, "entities": ents}}
    s, _ = req("POST", "/functions/v1/tg-bot", update, headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET})
    assert s == 200, s
    st = sql(f"select state from bot_sessions where tg_id = {who}")
    return json.loads(st) if st else None


def card(data, who=ME, chat=CHAT, chat_type="supergroup", cid="c"):
    """Кнопка на карточке черновика — той, которую бот прислал (её номер бот запомнил в черновике)."""
    st = json.loads(sql(f"select state from bot_sessions where tg_id = {who}") or "null") or {}
    upd = {"update_id": 3000, "callback_query": {"id": cid, "from": {"id": who, "is_bot": False, "first_name": "X"}, "data": data,
           "message": {"message_id": st.get("card"), "chat": {"id": chat, "type": chat_type}, "text": "карточка"}}}
    s, _ = req("POST", "/functions/v1/tg-bot", upd, headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET})
    assert s == 200, s


def nicks(ids):
    return set(sql("select coalesce(string_agg(nick, ','), '') from players where id::text in (" + ",".join(f"'{i}'" for i in ids) + ")").split(",")) - {""} if ids else set()


def case(text, mid):
    sql("delete from bot_sessions")
    return post(text, mid)


print("Разбор постов")
st = case("@eblsu_bot Сандуны 3ч с Деном и Шуриком", 1)
check("время и компания в падежах", st["dur"] == 180 and nicks(st["company"]) == {"Ден", "Шурик"}, st)
check("несколько «Сандунов» — бот уточняет", not st.get("bathId") and len(st["candidates"]) > 1 and st["query"] == "Сандуны", st)
st = case("@eblsu_bot зашли в Василевские с 18:00 до 21:30 с @den_tg", 2)
check("интервал времени и @username", st["dur"] == 210 and st["start"] == 18 * 60 and nicks(st["company"]) == {"Ден"}, st)
check("однозначная баня выбрана сразу", st.get("bathName") == "Василевские", st)
st = case("@eblsu_bot полтора часа в Дружбе с Денисом", 3)
check("«полтора часа», «с Денисом» — это Денис, а не Ден", st["dur"] == 90 and nicks(st["company"]) == {"Денис"}, st)
check("падеж бани: «в Дружбе» → Дружба", any("Дружба" in c["name"] for c in st["candidates"]), st)
st = case("@eblsu_bot Краснохолмские УУ", 4)
check("УУ и ничего похожего — сразу новая баня", st.get("newBath") == "Краснохолмские" and st["ultra"], st)
st = case("@eblsu_bot Банька у Петровича на Валдае", 5)
check("не нашёл и УУ не указана — спросит, новая ли", not st.get("newBath") and not st["candidates"] and st["query"], st)
st = case("@eblsu_bot Василевские https://yandex.ru/maps/?pt=37.6176,55.7558&z=16", 6)
check("ссылка на карту в посте даёт точку и не мешает поиску", st.get("geo") == {"lat": 55.7558, "lng": 37.6176} and st.get("bathName") == "Василевские", st)
st = case("@eblsu_bot сегодня в Дружбе с 19 до 22", 8)
check("«с 19 до 22» — три часа, заход в 19:00", st["dur"] == 180 and st.get("start") == 19 * 60, st)
st = case("@eblsu_bot частная баня у Пингвина уу", 9)
check("«частная» — это тип, а не часть названия", st.get("type") == "private" and "частн" not in (st.get("query") or "").lower(), st)
st = case("@eblsu_bot Сандуны 2ч, было человек 12", 15)
check("цену из текста поста не разбираем — только кнопками в карточке", st.get("price") is None and st.get("beerPrice") is None, st)
st = case("@eblsu_bot Сандуны 2ч по выходным, скидка до 18:00", 17)
check("будни/выходной и «скидка до» словами в посте — подсказка для кнопок мастера цены",
      st.get("priceWeekend") == "weekend" and st.get("priceBefore") == "18:00", st)
st = case("@eblsu_bot Сандуны 2ч до 18:00", 18)
check("«до 18:00» без слова «скидка» — не разбираем как скидку", st.get("priceBefore") is None, st)
st = case("@eblsu_bot Сандуны с Витьком, Королём, Пашкой и Серёгой", 10)
check("«Витьком», «Королём», «Пашкой», «Серёгой» — падежи ников", nicks(st["company"]) == {"Витёк", "Король", "Пашок", "Серёга"}, st)
sql("delete from bot_sessions")
st = post("@eblsu_bot Сандуны 2ч с Лехой", 11, who=901)
check("«с Лехой» — Леха (пишет Ден)", nicks(st["company"]) == {"Леха"}, st)
sql("delete from bot_sessions")
st = case("@eblsu_bot Сандуны 2ч. День длинный, по дороге десять минут стояли, данные потом, фильм, Виталий, пашня", 12)
check("обычные слова — не ники: день, дороге, десять, данные, фильм, Виталий, пашня", nicks(st["company"]) == set(), st)
st = case("@eblsu_bot Сандуны 2ч с @lekha_tg и @den_tg", 13)
check("автор, отметивший сам себя, в компанию не попадает", nicks(st["company"]) == {"Ден"}, st)
sql("delete from bot_sessions")
check("сообщения без отметки бота игнорируются", post("просто болтаем про Сандуны", 7) is None)
st = case("@eblsu_bot Полундра! Легкий пар", 16)
check("«Легкий пар» находит «Лёгкий пар» (ё ≠ е не мешает), «Полундра» — не часть названия (01.10 бот завёл «полундра Легкий пар»)",
      "полундра" not in (st.get("query") or "").lower() and any("Лёгкий пар" in c["name"] for c in st.get("candidates") or []), st)
tbath = sql("insert into baths (name, region, country, status) values ('поляна Тестгет, Поворот', 'Кабардино-Балкарская республика', 'Россия', 'ok') returning id").splitlines()[0]
st = case("@eblsu_bot Гостиница Къуанч, Тестгет", 14)
check("совпало одно слово из поста — баню сам не выбирает, показывает найденное (30.09 «Гостиница Къуанч, Чегет» стала «Поворотом»)",
      not st.get("bathId") and any(c["id"] == int(tbath) for c in st.get("candidates") or []), st)
st = case("@eblsu_bot поляна Тестгет", 15)
check("все слова в названии — выбирает сразу", st.get("bathId") == int(tbath), st)
card("eb")
st = json.loads(sql(f"select state from bot_sessions where tg_id = {ME}"))
check("«🏠 Баня» — выбрать заново: баня сброшена, в списке найденное (раньше тут же выбиралась та же)",
      not st.get("bathId") and any(c["id"] == int(tbath) for c in st.get("candidates") or []), st)
sql("delete from bot_sessions")
sql(f"delete from baths where id = {tbath}")


def press(data, who, mid=50):
    update = {"update_id": 1000 + mid, "callback_query": {"id": str(mid), "from": {"id": who, "is_bot": False, "first_name": "X"}, "data": data,
              "message": {"message_id": mid, "chat": {"id": CHAT, "type": "supergroup"}, "text": "⏳ прошло 2,5 часа. Долгая была?"}}}
    s, _ = req("POST", "/functions/v1/tg-bot", update, headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET})
    assert s == 200, s


print("Тип бани")
sql("update baths set type = null where name = 'Василевские'")
st = case("@eblsu_bot Василевские 2ч", 20)
check("у бани нет типа — карточка спросит", st.get("bathId") and not st.get("bathType"), st)
card("t:public")
check("автор выбрал «Общественная» — запомнено в черновике", json.loads(sql(f"select state from bot_sessions where tg_id = {ME}")).get("type") == "public")
sql("delete from bot_sessions")

print("Черновик и «В Комиссию»")
st = post("Василевские", 40, chat=ME, chat_type="private")
card("ed", chat=ME, chat_type="private")
st = post("3 часа", 41, chat=ME, chat_type="private")
check("время словами вместо кнопок закрывает вопрос «Сколько парились?»", st["dur"] == 180 and not st.get("awaiting"), st)
sql("delete from bot_sessions")
mine = lambda: int(sql("select count(*) from visits v join players p on p.id = v.created_by where p.nick = 'Леха' and v.source = 'bot' and v.created_at > now() - interval '5 minutes'"))
before = mine()
st = case("@eblsu_bot Василевские 2ч с Деном", 42)
with ThreadPoolExecutor(2) as ex:
    list(ex.map(lambda i: card("send", cid=f"s{i}"), range(2)))
card("send", cid="s3")
check("двойное нажатие «✅ В Комиссию» — один поход", mine() - before == 1, mine() - before)
row = sql("select v.id || '|' || v.source || '|' || (v.tg_link is not null) || '|' || count(vp.player_id) from visits v join visit_players vp on vp.visit_id = v.id "
          "join players p on p.id = v.created_by where p.nick = 'Леха' and v.source = 'bot' group by v.id order by v.id desc limit 1").split("|")
check("поход из бота сохранил ссылку на пост, компания записана", row[1:] == ["bot", "true", "2"], row)
check("заход — время поста, длительность не вычитается (баню отмечают сразу после входа)",
      sql(f"select entered_at = posted_at from visits where id = {row[0]}") == "t")
sql(f"delete from visits where id = {row[0]}")

print("Долгая — сам участник, через 2,5–8 часов после захода")
def visit_ago(hours, people=("Леха",)):
    v = sql(f"insert into visits (bath_id, entered_at, duration_min, created_by, source) select 5, now() - interval '{hours} hours', 60, id, 'bot' from players where nick='Леха' returning id").splitlines()[0]
    sql(f"insert into visit_players (visit_id, player_id) select {v}, id from players where nick in ({','.join(repr(n) for n in people)})")
    return v
dur = lambda v: int(sql(f"select duration_min from visits where id = {v}"))
sql("delete from visits where source = 'bot' and created_at > now() - interval '1 day' and created_by in (select id from players where nick in ('Леха', 'Ден'))")
vid = visit_ago(3)
press(f"yl:{vid}", 901)
check("чужой кнопкой не отметить", dur(vid) == 60)
press(f"yl:{vid}", ME)
check("кнопка «Да, долгая» (старые карточки) — поход долгий без фото", dur(vid) > 150)
sql(f"delete from visits where id = {vid}")
vid = visit_ago(10)
press(f"yl:{vid}", ME)
check("позже 8 часов после захода — только Комиссия", dur(vid) == 60)
sql(f"delete from visits where id = {vid}")
vid = visit_ago(3, ("Леха", "Ден"))
sql("delete from bot_sessions")
post("@eblsu_bot долгая была", 30, who=901)
check("«@бот долгая была» от Дена через 3 часа — поход долгий, черновика нет", dur(vid) > 150 and sql("select count(*) from bot_sessions where tg_id = 901") == "0")
sql(f"delete from visits where id = {vid}")
vid = visit_ago(4)
post("долгая", 31, chat=ME, chat_type="private")
check("«долгая» в личку боту — тоже долгая", dur(vid) > 150)
sql(f"delete from visits where id = {vid}")
vid = visit_ago(0.5)
post("@eblsu_bot долгая будет", 32)
check("«долгая будет» через полчаса после захода — можно сразу, долгая", dur(vid) > 150)
sql(f"delete from visits where id = {vid}")
st = case("@eblsu_bot Сандуны долгая с Деном", 33)
check("«Сандуны долгая с Деном» — это новый пост с долгой, а не отметка", (st or {}).get("dur") == 180 and nicks(st.get("company", [])) == {"Ден"}, st)
sql("delete from bot_sessions")

print("Решение Комиссии — одинаково откуда угодно")
# на локальном стенде триггер должен звать локальные функции, а не боевого бота
sql("""update settings set value = '"http://supabase_kong_ebl:8000/functions/v1"' where key = 'functions_url'""")
vid = sql("insert into visits (bath_id, entered_at, duration_min, created_by) select 5, now() - interval '2 hours', 90, id from players where nick='Леха' returning id").splitlines()[0]
sql(f"insert into bot_posts (visit_id, chat_id, source_msg, card_msg, bath_id) values ({vid}, {CHAT}, 777, 778, 5)")
announced = lambda: sql(f"select coalesce(announced, '') from bot_posts where visit_id = {vid}")
def wait_announced(want):
    # решение объявляет бот, которого зовёт триггер через pg_net (ждёт до 30 с): 9 с на занятом стенде не хватало (15.10)
    for _ in range(100):
        if announced() == want: return True
        time.sleep(0.3)
    return False
sql(f"update visits set status = 'rejected', moderated_by = (select id from players where nick='Витёк') where id = {vid}")
check("отклонили не кнопкой (как с сайта) — бот объявляет сам", wait_announced("rejected"), announced())
verdict = lambda: req("POST", f"/functions/v1/tg-bot?verdict={vid}", {})[1]
check("повторный вызов ничего не шлёт второй раз", verdict() == {"announced": False})
sql(f"update visits set status = 'ok' where id = {vid}")
check("передумали и засчитали — объявляется новое решение", wait_announced("ok"), announced())
sql(f"delete from visits where id = {vid}")

print("Поход с сайта")
vid = sql("insert into visits (bath_id, entered_at, duration_min, created_by) select 5, now() - interval '2 hours', 180, id from players where nick='Махмуд' returning id").splitlines()[0]
check("отмечен на сайте — бот знает, что он с сайта", sql(f"select source from visits where id = {vid}") == "site")
req("POST", f"/functions/v1/tg-bot?new={vid}", {})   # триггер зовёт то же самое — кто первый, тот и пишет
check("бот пишет о нём в чат лиги и Комиссии (свежий, ждёт решения)",
      sql(f"select chat_id from bot_posts where visit_id = {vid}") == sql("select value #>> '{}' from settings where key = 'league_chat'"))
check("второй раз о том же походе не пишет", req("POST", f"/functions/v1/tg-bot?new={vid}", {})[1] == {"notified": False})
# Комиссия завела поход за участника на сайте — в посте и уведомлении видно, кто внёс (иначе «Махмуд отметил», а он не отмечал)
# упавший прогон оставлял этот поход на решении — и следующий спотыкался на «ждать нечего» (20.10)
sql("delete from visits where bath_id = 5 and created_by = (select id from players where nick='Махмуд') and entered_by = (select id from players where nick='Витёк')")
seen_by = len(TELEGRAM.calls)
vby = sql("insert into visits (bath_id, entered_at, duration_min, created_by, entered_by) select 5, now() - interval '3 hours', 120, "
          "(select id from players where nick='Махмуд'), (select id from players where nick='Витёк') returning id").splitlines()[0]
req("POST", f"/functions/v1/tg-bot?new={vby}", {})
for _ in range(10):   # пост и уведомление уходят не мгновенно — ждём до 3 с
    texts = [p.get("text") or "" for m, p in TELEGRAM.calls[seen_by:] if m == "sendMessage"]
    if any("внёс Витёк" in t for t in texts) and len(texts) >= 2: break
    time.sleep(0.3)
check("поход внесла Комиссия — в чате «(внёс Витёк)», Комиссии — «· внёс Витёк»",
      any("Махмуд</b> (внёс Витёк)" in t for t in texts) and any("· внёс Витёк" in t for t in texts), texts)
sql(f"delete from visits where id = {vby}")
# 01.11: бот рассылал дольше 30 секунд — база не дождалась, в ОУД и Комиссии пришло с опозданием. Триггер теперь зовёт с
# &bg=1 (бот отвечает сразу), а потерянное досылает проверка ?sweep (cron ebl-notify-sweep)
vbg = sql("insert into visits (bath_id, entered_at, duration_min, created_by) select 6, now() - interval '1 hour', 120, id from players where nick='Махмуд' returning id").splitlines()[0]
sql(f"delete from bot_posts where visit_id = {vbg}")   # триггер мог успеть — делаем вид, что уведомление потерялось
s_bg, r_bg = req("POST", f"/functions/v1/tg-bot?new={vbg}&bg=1", {})
check("вызов из триггера (&bg=1) — бот отвечает сразу «принял», рассылает после ответа", s_bg == 202 and r_bg == {"accepted": True}, (s_bg, r_bg))
for _ in range(20):
    if sql(f"select count(*) from bot_posts where visit_id = {vbg}") == "1": break
    time.sleep(0.3)
check("…и после ответа пост в чате лиги всё-таки написан", sql(f"select count(*) from bot_posts where visit_id = {vbg}") == "1")
sql(f"delete from visits where id = {vbg}")
# потерянное уведомление: триггер на время выключен (без адреса функций) — бот о походе не узнал
furl = sql("select value::text from settings where key = 'functions_url'")
sql("update settings set value = 'null'::jsonb where key = 'functions_url'")
vbg = sql("insert into visits (bath_id, entered_at, duration_min, created_by, created_at) select 6, now() - interval '1 hour', 120, id, now() - interval '3 minutes' from players where nick='Махмуд' returning id").splitlines()[0]
sql(f"update settings set value = '{furl}'::jsonb where key = 'functions_url'")
seen_sw = len(TELEGRAM.calls)
sw = req("POST", "/functions/v1/tg-bot?sweep=1", {})[1]
check("потерянное уведомление (поход с сайта без поста) — проверка досылает в чат и Комиссии",
      sw.get("sent", 0) >= 1 and sql(f"select count(*) from bot_posts where visit_id = {vbg}") == "1"
      and sum(1 for m, p in TELEGRAM.calls[seen_sw:] if m == "sendMessage" and "Поход с сайта" in (p.get("text") or "")) >= 1, sw)
check("…повторная проверка ничего не дублирует", req("POST", "/functions/v1/tg-bot?sweep=1", {})[1].get("sent") == 0)
sql(f"delete from visits where id = {vbg}")
print("Фотографии с сайта в одной карточке ОУД")
oud = int(sql("select value #>> '{}' from settings where key = 'league_chat'"))
oud_msg = int(sql(f"select card_msg from bot_posts where visit_id = {vid}"))
start_ph = len(TELEGRAM.calls)
def card_edits(method):
    return [p for m, p in TELEGRAM.calls[start_ph:] if m == method and p.get("chat_id") == oud and p.get("message_id") == oud_msg]

def wait_photo(test):
    for _ in range(60):
        if test(): return True
        time.sleep(0.25)
    return False

def switch_photo(data, msg):
    update = {"update_id": 8031, "callback_query": {"id": "turn", "from": {"id": ME, "first_name": "Леха"},
              "message": {"chat": {"id": oud, "type": "supergroup"}, "message_id": msg}, "data": data}}
    assert req("POST", "/functions/v1/tg-bot", update, headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET})[0] == 200

sql(f"""insert into visit_photos(visit_id,added_by,source,ready,hidden)
    select id,created_by,'site',i=1,i=2 from visits cross join generate_series(1,6) i where id={vid}""")
pics = sql(f"select id||'|'||key from visit_photos where visit_id={vid} order by id").splitlines()
old, hidden, first, second, third, incomplete = [line.split('|') for line in pics]
sql(f"update visit_photos set ready=true,oud_pending=true where id in ({hidden[0]},{first[0]},{second[0]},{third[0]})")
check("пачка фото меняет исходное сообщение в ОУД, незагруженные и скрытые пропускаем",
      wait_photo(lambda: sql(f"select count(*) from visit_photos where visit_id={vid} and oud_pending=false") == "3")
      and len(card_edits("editMessageMedia")) == 1)
pic = card_edits("editMessageMedia")[0]
arrows = pic["reply_markup"]["inline_keyboard"][-1]
check("листать можно только три новых фото, в подписи есть статус и общее число фото",
      pic["media"]["media"].endswith(first[1] + ".jpg") and "1 / 3" in arrows[1]["text"]
      and "Ждёт Комиссию" in pic["media"]["caption"] and "📷 4 фото" in pic["media"]["caption"], pic)
switch_photo(arrows[-1]["callback_data"], oud_msg + 1)
switch_photo(f"oph:{vid}:{hidden[0]}", oud_msg)
check("подмена карточки и скрытое фото не меняют пост", len(card_edits("editMessageMedia")) == 1)
switch_photo(arrows[-1]["callback_data"], oud_msg)
check("стрелка меняет снимок в том же сообщении", card_edits("editMessageMedia")[-1]["media"]["media"].endswith(second[1] + ".jpg"))
req("POST", f"/functions/v1/tg-bot?refresh={vid}", {})
check("повторная синхронизация не публикует фото ещё раз", len(card_edits("editMessageMedia")) == 2
      and not any(m.startswith("send") and p.get("chat_id") == oud for m, p in TELEGRAM.calls[start_ph:]))
sql(f"update visits set status = 'rejected', moderated_by = (select id from players where nick='Леха') where id = {vid}")
check("решение — в чат лиги, ответом на этот пост", wait_announced("rejected")
      and sql(f"select chat_id from bot_posts where visit_id = {vid}") == sql("select value #>> '{}' from settings where key = 'league_chat'"), announced())
check("и тоже только один раз", verdict() == {"announced": False})
check("решение Комиссии меняет подпись под выбранным фото и сохраняет стрелки",
      wait_photo(lambda: any("Не засчитано" in p["caption"] and "2 / 3" in p["reply_markup"]["inline_keyboard"][-1][1]["text"]
                             for p in card_edits("editMessageCaption"))))
sql(f"update visit_photos set hidden=true where id={second[0]}")
check("если снимок скрыли, в карточке остаются только доступные фото",
      wait_photo(lambda: card_edits("editMessageMedia")[-1]["media"]["media"].endswith(first[1] + ".jpg")
                 and "1 / 2" in card_edits("editMessageMedia")[-1]["reply_markup"]["inline_keyboard"][-1][1]["text"]))
sql(f"delete from visits where id = {vid}")
# старое решение по походу с сайта без поста: ?verdict открыт всем — повторно в чат не объявляем
vid = sql("insert into visits (bath_id, entered_at, duration_min, created_by, status, moderated_at, created_at) select 5, now() - interval '5 hours', 120, id, "
          "'rejected', now() - interval '1 hour', now() - interval '1 day' from players where nick='Махмуд' returning id").splitlines()[0]
check("старое решение по ?verdict не переобъявляется", verdict() == {"announced": False} and sql(f"select count(*) from bot_posts where visit_id = {vid}") == "0")
sql(f"update visits set moderated_at = now() where id = {vid}")
check("свежее — объявляется", verdict() == {"announced": True})
sql(f"delete from visits where id = {vid}")

print("Ответы на карточку словами")
sql("delete from bot_sessions")
before = mine()
post("Василевские 2ч с Деном", 70, chat=ME, chat_type="private")
st = post("один", 71, chat=ME, chat_type="private")
check("«один» ответом на карточку — без компании, даже если бот не спрашивал", st and st["company"] == [], st)
st = post("что-то непонятное", 72, chat=ME, chat_type="private")
check("непонятный ответ черновик не ломает", st and st.get("bathName") == "Василевские" and st["company"] == [], st)
post("да", 73, chat=ME, chat_type="private")
check("«да» на «всё верно?» — поход ушёл в Комиссию, как кнопкой", mine() - before == 1 and sql(f"select count(*) from bot_sessions where tg_id = {ME}") == "0", mine() - before)
# 25.10: поход из лички ОУД не видел вовсе — теперь в чат лиги уходит копия карточки (Толмач)
dm = sql("select max(v.id) from visits v join players p on p.id = v.created_by where p.nick = 'Леха' and v.source = 'bot'")
league = int(sql("select value #>> '{}' from settings where key = 'league_chat'"))
copy = sql(f"select league_chat || '|' || league_msg from bot_posts where visit_id = {dm}").split("|")
check("поход из лички — копия карточки в чате лиги: «… отметил баню в личке бота», ждёт Комиссию",
      copy[0] == str(league) and int(copy[1] or 0) > 0
      and any(m == "sendMessage" and int(p.get("chat_id") or 0) == league and "в личке бота" in (p.get("text") or "") and "Ждёт Комиссию" in p["text"]
              for m, p in TELEGRAM.calls), copy)
check("…?refresh второй копии не пишет", sql(f"select league_msg from bot_posts where visit_id = {dm}") == copy[1]
      and req("POST", f"/functions/v1/tg-bot?refresh={dm}", {})[0] == 200 and sql(f"select league_msg from bot_posts where visit_id = {dm}") == copy[1])
seen = len(TELEGRAM.calls)
sql(f"update visits set status = 'ok', moderated_at = now(), moderated_by = (select id from players where nick = 'Витёк') where id = {dm}")
req("POST", f"/functions/v1/tg-bot?verdict={dm}", {})   # триггер зовёт то же самое — кто первый, тот и объявляет
copy_edited = lambda: any(m == "editMessageText" and int(p.get("chat_id") or 0) == league and int(p.get("message_id") or 0) == int(copy[1])
                          and "Засчитано" in (p.get("text") or "") for m, p in TELEGRAM.calls[seen:])
for _ in range(20):
    if copy_edited(): break
    time.sleep(0.3)
check("…решение Комиссии — и в копии в чате лиги", copy_edited())
start_ph = len(TELEGRAM.calls)
oud_msg = int(copy[1])
sql(f"""insert into visit_photos(visit_id,added_by,source,ready,oud_pending,created_at)
    select id,created_by,'site',true,true,now()-interval '3 minutes' from visits where id={dm}""")
req("POST", "/functions/v1/tg-bot?sweep=1", {})
check("после сбоя фото из ленты попадает в засчитанную копию ОУД, без дубля в личку",
      len(card_edits("editMessageMedia")) == 1 and "Засчитано" in card_edits("editMessageMedia")[0]["media"]["caption"]
      and not any(m == "editMessageMedia" and p["chat_id"] != league for m, p in TELEGRAM.calls[start_ph:]))
sql(f"delete from visits where id = {dm}")

print("Компания — явный выбор")
# В начале сезона лидеров может ещё не быть. Два реальных кандидата из недавнего совместного похода.
recent = sql("insert into visits (bath_id, entered_at, duration_min, status, created_by) "
             "select 3, now() - interval '3 days', 120, 'ok', id from players where nick='Леха' returning id").splitlines()[0]
sql(f"insert into visit_players (visit_id, player_id) select {recent}, id from players where nick in ('Леха', 'Ден', 'Фил')")
den = sql("select id from players where nick = 'Ден'")
state = lambda who=ME: json.loads(sql(f"select state from bot_sessions where tg_id = {who}") or "null") or {}
st = case("@eblsu_bot Василевские 2ч", 80)
check("компании в посте нет — бот спрашивает кнопками, а не пишет молча «один»", st.get("companyOk") is False and len(st.get("suggest") or []) > 0, st)
before = mine()
card("send", cid="n1")
check("пока компания не выбрана, «В Комиссию» не отправляет", mine() == before)
card(f"cp:{den}")
check("кнопка с ником добавляет попутчика", nicks(state().get("company", [])) == {"Ден"} and state().get("companyOk") is True, state())
card(f"cp:{den}")
check("повторное нажатие убирает", state().get("company") == [] and state().get("companyOk") is False, state())
card("c1")
check("«🙋 Один» — компания выбрана", state().get("companyOk") is True and state().get("company") == [] and not state().get("picking"), state())
check("«один» прямо в посте — бот не переспрашивает", case("@eblsu_bot Василевские 2ч один", 81).get("companyOk") is True)
from local import TELEGRAM
def card_kb(who=ME):
    """Кнопки последней версии карточки черновика — как их видит участник."""
    cid = state(who).get("card")
    for m, p in reversed(TELEGRAM.calls):
        if m in ("editMessageText", "sendMessage") and (int(p.get("message_id") or 0) == cid or m == "sendMessage"):
            return [b.get("callback_data") for row in (p.get("reply_markup") or {}).get("inline_keyboard", []) for b in row], \
                   [b.get("text") for row in (p.get("reply_markup") or {}).get("inline_keyboard", []) for b in row]
    return [], []
case("@eblsu_bot Василевские 2ч", 84)
card(f"cp:{den}")
data, texts = card_kb()
check("отметил ник — выбор сразу: в карточке «В Комиссию», ник с галочкой, без «Готово»",
      state().get("companyOk") is True and "send" in data and "✓ Ден" in texts and "cd" not in data, texts)
check("и можно отметить ещё кого-то — кнопки с никами остались", sum(1 for d in data if d and d.startswith("cp:")) >= 2, texts)
card("send", cid="n2")
check("один человек отмечен — «В Комиссию» сразу отправляет", sql(f"select count(*) from bot_sessions where tg_id = {ME}") == "0")
sql("delete from visits where id = (select max(v.id) from visits v join players p on p.id = v.created_by where p.nick = 'Леха' and v.source = 'bot')")

sql(f"delete from visits where id={recent}")

print("Цена, пиво и пасхалки")
bath = "(select id from baths where name = 'Dublinger')"
sql("delete from bot_sessions")
sql("update baths set type = null where name = 'Amalienbad'")   # предыдущий прогон мог уже разметить тип со слов автора
sql("delete from bath_prices where bath_id = (select id from baths where name = 'Amalienbad')")
sql("delete from bath_beer_prices where bath_id = (select id from baths where name = 'Amalienbad')")
before = mine()
st = post("Amalienbad 2ч один, хуитнес", 187, chat=ME, chat_type="private")
check("однозначная баня, тип со слов автора — истории цены нет, кнопка «Цена» без «Изменить»",
      st.get("bathName") == "Amalienbad" and st.get("type") == "spa" and st.get("companyOk") is True
      and st.get("price") is None and not st.get("priceFromHistory"), st)
data, _ = card_kb(who=ME)
check("01.11: бот цену больше не спрашивает — кнопок «💰 Цена» и «✏️ Изменить» в карточке нет (цену вписывают на сайте с оценкой)",
      not any(d in ("ap", "pe", "ab", "be") or (d or "").startswith("pw:") for d in data), data)
# дальше — старые карточки, где кнопки ещё были: мастер цены по нажатию работает как раньше
card("ap", who=ME, chat=ME, chat_type="private", cid="ap1")
data, _ = card_kb(who=ME)
check("шаг 1 мастера цены — будни/выходной/скидка до часа/одна цена", {"pw:weekday", "pw:weekend", "pkb", "pw:any"} <= set(data), data)
card("pw:weekday", who=ME, chat=ME, chat_type="private", cid="pw1")
check("кнопка «Будни» — выбор сохранён в черновике", state(ME).get("priceWeekend") == "weekday")
data, _ = card_kb(who=ME)
check("после будни/выходной — шаг валюты", any(d and d.startswith("pc:") for d in data), data)
seen = len(TELEGRAM.calls)
card("pc:RUB", who=ME, chat=ME, chat_type="private", cid="pc1")
sent = [p.get("text") or "" for m, p in TELEGRAM.calls[seen:] if m == "sendMessage"]
edits = [p.get("text") or "" for m, p in TELEGRAM.calls[seen:] if m == "editMessageText"]
check("после валюты — вопрос про цену строкой в карточке, без отдельного сообщения (30.09 — мусор в чате)",
      not any("Сколько стоил" in t for t in sent) and any("💰 Цена входа? Напиши цифру." in t for t in edits), (sent, edits))
st = post("6000", 188, chat=ME, chat_type="private")
check("цифра принята как цена входа", st.get("price") == 6000 and st.get("awaitPriceFor") is None, st)
data, _ = card_kb(who=ME)
check("после цены входа — кнопки «🍺 Пиво» в новой карточке нет", "ab" not in data, data)
seen = len(TELEGRAM.calls)
card("ab", who=ME, chat=ME, chat_type="private", cid="ab1")
sent = [p.get("text") or "" for m, p in TELEGRAM.calls[seen:] if m == "sendMessage"]
edits = [p.get("text") or "" for m, p in TELEGRAM.calls[seen:] if m == "editMessageText"]
check("кнопка «Пиво» — тоже строкой в карточке", not any("Сколько стоило" in t for t in sent)
      and any("🍺 Цена пива? Напиши цифру." in t for t in edits), (sent, edits))
st = post("299,5", 189, chat=ME, chat_type="private")   # 25.10: центы — для евро и др.; рубли — только целые
check("цена с центами в рублях — округлена до целых", st.get("beerPrice") == 300, st)
seen = len(TELEGRAM.calls)
post("да", 190, chat=ME, chat_type="private")
check("поход ушёл в Комиссию", mine() - before == 1)
sent = [p.get("text") or "" for m, p in TELEGRAM.calls[seen:] if m in ("sendMessage", "editMessageText")]
check("цена и пиво — в подтверждении без пометки «со слов автора» (она осталась только у типа бани)",
      any("💰 6000 ₽ · будни" in t for t in sent) and any("🍺 300 ₽" in t for t in sent), sent)
check("цена дороже 5500, внесённая только в этом раунде, — пасхалка уже есть (по настоящей цене после записи)",
      any(("пижон" in t or "Наши люди" in t) for t in sent), sent)
check("тип «хуитнес» выбран только в этом раунде — своя пасхалка в этот раз не срабатывает (bathType смотрели до записи)",
      not any(("заебали хуитнесы" in t or "заблочим" in t) for t in sent), sent)
sql("delete from visits where id = (select max(v.id) from visits v join players p on p.id = v.created_by where p.nick = 'Леха' and v.source = 'bot')")

sql("delete from bot_sessions")
sql(f"delete from bath_prices where bath_id = {bath}")
sql(f"delete from bath_beer_prices where bath_id = {bath}")
sql(f"insert into bath_prices (bath_id, price, currency, created_by) select id, 6000, 'RUB', (select id from players where nick = 'Леха') from baths where name = 'Dublinger'")
sql(f"insert into bath_beer_prices (bath_id, price, currency, created_by) select id, 350, 'RUB', (select id from players where nick = 'Леха') from baths where name = 'Dublinger'")
before = mine()
seen = len(TELEGRAM.calls)
post("Dublinger 2ч один", 191, chat=ME, chat_type="private")
sent = [p.get("text") or "" for m, p in TELEGRAM.calls[seen:] if m in ("sendMessage", "editMessageText")]
data, _ = card_kb(who=ME)
check("цена и пиво уже известны (с сайта) — подставлены строкой, кнопок цены нет (01.11)",
      not any(d in ("pe", "be", "ap", "ab") for d in data)
      and any("6000 ₽ — как в прошлый раз" in t for t in sent) and any("350 ₽ — как в прошлый раз" in t for t in sent), sent)
seen = len(TELEGRAM.calls)
card("send", who=ME, chat=ME, chat_type="private", cid="j2")
check("подставленная без изменений цена — новую строку истории не плодит",
      sql(f"select count(*) from bath_prices where bath_id = {bath}") == "1"
      and sql(f"select count(*) from bath_beer_prices where bath_id = {bath}") == "1")
check("поход ушёл в Комиссию", mine() - before == 1)
sent = [p.get("text") or "" for m, p in TELEGRAM.calls[seen:] if m in ("sendMessage", "editMessageText")]
check("в подтверждении — та же цена и пиво", any("💰 6000 ₽" in t for t in sent) and any("🍺 350 ₽" in t for t in sent), sent)
check("баня уже хуитнес и цена уже выше 5500 (настоящая, не по этому посту) — обе пасхалки",
      any(("пижон" in t or "Наши люди" in t) for t in sent) and any(("заебали хуитнесы" in t or "заблочим" in t) for t in sent), sent)
sql("delete from visits where id = (select max(v.id) from visits v join players p on p.id = v.created_by where p.nick = 'Леха' and v.source = 'bot')")

sql("delete from bot_sessions")
post("Dublinger 2ч один", 192, chat=ME, chat_type="private")
card("pe", who=ME, chat=ME, chat_type="private", cid="pe1")
data, _ = card_kb(who=ME)
check("«✏️ Изменить» сбрасывает подстановку и заводит тот же мастер, что и без истории",
      {"pw:weekday", "pw:weekend", "pkb", "pw:any"} <= set(data), data)
card("pw:any", who=ME, chat=ME, chat_type="private", cid="pw2")
card("pc:RUB", who=ME, chat=ME, chat_type="private", cid="pc2")
post("7000", 193, chat=ME, chat_type="private")
post("да", 194, chat=ME, chat_type="private")
check("цена со слов автора отличается от прошлой — новая строка истории (участнику верим, не проверяем)",
      sql(f"select count(*) from bath_prices where bath_id = {bath}") == "2")
sql("delete from visits where id = (select max(v.id) from visits v join players p on p.id = v.created_by where p.nick = 'Леха' and v.source = 'bot')")
sql("delete from bot_sessions")
sql(f"delete from bath_prices where bath_id = {bath}")
sql(f"delete from bath_beer_prices where bath_id = {bath}")

sql("delete from bot_sessions")
sql(f"insert into bath_prices (bath_id, price, currency, is_weekend, created_by) select id, 400, 'RUB', false, (select id from players where nick = 'Леха') from baths where name = 'Dublinger'")
sql(f"insert into bath_prices (bath_id, price, currency, is_weekend, created_by) select id, 600, 'RUB', true, (select id from players where nick = 'Леха') from baths where name = 'Dublinger'")
before = mine()
seen = len(TELEGRAM.calls)
st = post("Dublinger 2ч один", 195, chat=ME, chat_type="private")
sent = [p.get("text") or "" for m, p in TELEGRAM.calls[seen:] if m in ("sendMessage", "editMessageText")]
data, _ = card_kb(who=ME)
check("несколько действующих цен сразу (будни/выходной) — показаны обе, автор их не выбирает",
      st.get("price") is None and st.get("priceFromHistory") is True
      and any("400 ₽ · будни" in t and "600 ₽ · выходной" in t for t in sent)
      and "ap" not in data and not any("Кнопкой ниже" in t for t in sent), sent)
seen = len(TELEGRAM.calls)
post("да", 196, chat=ME, chat_type="private")
sent = [p.get("text") or "" for m, p in TELEGRAM.calls[seen:] if m in ("sendMessage", "editMessageText")]
check("поход ушёл в Комиссию без выбора одной цены, историю не трогали",
      mine() - before == 1 and sql(f"select count(*) from bath_prices where bath_id = {bath}") == "2")
check("в подтверждении цену не показываем — она неоднозначна, автор её не подтверждал", not any("💰" in t for t in sent), sent)
sql("delete from visits where id = (select max(v.id) from visits v join players p on p.id = v.created_by where p.nick = 'Леха' and v.source = 'bot')")
sql("delete from bot_sessions")
sql(f"delete from bath_prices where bath_id = {bath}")
sql(f"delete from bath_beer_prices where bath_id = {bath}")

print("«#баня» — вместо отметки бота")
st = case("#баня Василевские 2ч с Деном", 85)
check("«#баня …» — черновик, как с отметкой бота", (st or {}).get("bathName") == "Василевские" and nicks(st.get("company", [])) == {"Ден"}
      and "#" not in (st.get("query") or ""), st)
check("«#банька» — тоже", (case("#банька Василевские один", 86) or {}).get("bathName") == "Василевские")
sql("delete from bot_sessions")
check("другие хэштеги бота не зовут", post("#сауна Василевские огонь", 87) is None)
def mention(text, name, mid, uid=777777):
    sql("delete from bot_sessions")
    upd = {"update_id": mid, "message": {"message_id": mid, "date": now(), "chat": {"id": CHAT, "type": "supergroup"},
           "from": {"id": ME, "is_bot": False, "first_name": "Alexey"}, "text": text,
           "entities": [{"type": "mention", "offset": 0, "length": 10},
                        {"type": "text_mention", "offset": text.index(name), "length": len(name), "user": {"id": uid, "is_bot": False, "first_name": "X"}}]}}
    req("POST", "/functions/v1/tg-bot", upd, headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET})
    return state()
st = mention("@eblsu_bot Василевские с Мамонтов", "Мамонтов", 82)
check("упоминание по имени «Мамонтов» (синей ссылкой) — кличка Дена, в название бани не попадает",
      st.get("bathName") == "Василевские" and nicks(st.get("company", [])) == {"Ден"}, st)
st = mention("@eblsu_bot Василевские с Кузьмичом", "Кузьмичом", 85)
check("незнакомое упоминание по имени — не часть бани, бот спрашивает, кто это",
      st.get("bathName") == "Василевские" and st.get("unknown") == ["Кузьмичом"] and st.get("companyOk") is False, st)

print("Этот поход уже отмечен")
vas = sql("select id from baths where name = 'Василевские' limit 1")
dup = sql(f"insert into visits (bath_id, entered_at, duration_min, created_by, source) select {vas}, now() - interval '1 hour', 120, id, 'bot' from players where nick = 'Ден' returning id").splitlines()[0]
sql(f"insert into visit_players (visit_id, player_id) select {dup}, id from players where nick in ('Ден', 'Леха')")
st = case("@eblsu_bot Василевские 2ч", 83)
check("Ден уже отметил Василевские с Лехой — бот говорит, что второй раз не нужно", (st.get("dup") or {}).get("by") == "Ден", st)
check("и первым в подсказках попутчиков — Ден", (st.get("suggest") or [None])[0] == den, st.get("suggest"))
from local import TELEGRAM
tg_after = lambda n: TELEGRAM.calls[n:]
cid, n0 = state().get("card"), len(TELEGRAM.calls)
card("dx")
check("«Не отмечаю» — черновик убран", sql(f"select count(*) from bot_sessions where tg_id = {ME}") == "0")
check("в группе карточка удалена, а не переписана (мусор в чате)", any(m == "deleteMessage" and int(p.get("message_id") or 0) == cid for m, p in tg_after(n0))
      and not any(m == "editMessageText" and int(p.get("message_id") or 0) == cid for m, p in tg_after(n0)), tg_after(n0))
case("@eblsu_bot Сандуны 2ч один", 88)
cid, n0 = state().get("card"), len(TELEGRAM.calls)
card("x", cid="x1")
check("«✖️ Отмена» в группе — карточку удаляет, «Черновик отменён.» в чат не пишет",
      any(m == "deleteMessage" and int(p.get("message_id") or 0) == cid for m, p in tg_after(n0))
      and not any("Черновик отменён" in str(p.get("text") or "") for m, p in tg_after(n0)), tg_after(n0))
sql("delete from bot_sessions")
post("Сандуны 2ч один", 89, chat=ME, chat_type="private")
cid, n0 = state().get("card"), len(TELEGRAM.calls)
card("x", chat=ME, chat_type="private", cid="x2")
check("в личке отмена — строкой «Черновик отменён.» в карточке", any(m == "editMessageText" and int(p.get("message_id") or 0) == cid
      and "Черновик отменён" in (p.get("text") or "") for m, p in tg_after(n0)), tg_after(n0))
case("@eblsu_bot Василевские 2ч", 84)
card("do")
check("«Это другой поход» — продолжаем оформлять", state().get("dupOk") is True, state())
sql(f"delete from visits where id = {dup}")
sql("delete from bot_sessions")

def wait(q, want):
    # триггер → pg_net → функция → правка: сразу после перезапуска supabase functions serve или на занятом стенде это
    # бывает дольше 20 с (30.09, 07.10 и 16.10 так останавливалась выкладка) — ждём до 40 с, проверка та же
    for _ in range(100):
        if sql(q) == want: return True
        time.sleep(0.4)
    return False


print("Клички")
pid = lambda nick: sql(f"select id from players where nick = '{nick}'")
sql("delete from player_aliases where alias in ('Кабаном', 'Кабан')")
check("«с Мамонтовым» — кличка Дена", nicks(case("@eblsu_bot Василевские 2ч с Мамонтовым", 90)["company"]) == {"Ден"})
check("«с Демоном и Уважаемым» — Фил и Шурик", nicks(case("@eblsu_bot Василевские 2ч с Демоном и Уважаемым", 91)["company"]) == {"Фил", "Шурик"})
check("«уважаемый» в обычной фразе — не Шурик", "Шурик" not in nicks(case("@eblsu_bot Василевские 2ч, пар уважаемый", 92)["company"]))
st = case("@eblsu_bot Василевские 2ч с Кабаном", 93)
check("незнакомое имя после «с» — не баня, бот спросит, кто это", st.get("unknown") == ["Кабаном"] and st.get("bathName") == "Василевские", st)
card(f"cp:{pid('Хвост')}")
card("al")
check("выбрал человека кнопкой и «💾 Запомнить» — кличка сохранена",
      sql("select p.nick from player_aliases a join players p on p.id = a.player_id where a.alias = 'Кабаном'") == "Хвост")
check("в следующий раз узнаёт сам и в другом падеже", nicks(case("@eblsu_bot Василевские 2ч с Кабаном и Кабану", 94)["company"]) == {"Хвост"})
sql("delete from player_aliases where alias = 'Кабаном'")
sql("delete from bot_sessions")
post("кличка Кабан = Хвост", 95, chat=ME, chat_type="private")
check("Комиссия в личке: «кличка Кабан = Хвост» — сохранена", sql("select p.nick from player_aliases a join players p on p.id = a.player_id where a.alias = 'Кабан'") == "Хвост")
post("убери кличку Кабан", 96, chat=ME, chat_type="private")
check("«убери кличку Кабан» — убрана", sql("select count(*) from player_aliases where alias = 'Кабан'") == "0")
post("кличка Кабан = Хвост", 97, who=901, chat=901, chat_type="private")
check("не Комиссия — кличку командой не добавить", sql("select count(*) from player_aliases where alias = 'Кабан'") == "0")
sql("delete from bot_sessions")

print("Живая карточка — без новых сообщений в чате")
CARD = 4242
vid = sql("insert into visits (bath_id, entered_at, duration_min, created_by, source) select 5, now() - interval '3 hours', 60, id, 'bot' from players where nick = 'Леха' returning id").splitlines()[0]
sql(f"insert into visit_players (visit_id, player_id) select {vid}, id from players where nick in ('Леха', 'Ден')")
sql(f"insert into bot_posts (visit_id, chat_id, source_msg, card_msg, bath_id, card_text, geo_msg) values ({vid}, {CHAT}, 4241, {CARD}, 5, 'Ушло в Комиссию ✅', {CARD})")
def reply_card(text, mid, who=ME):
    upd = {"update_id": 5000 + mid, "message": {"message_id": mid, "date": now(), "chat": {"id": CHAT, "type": "supergroup"},
           "from": {"id": who, "is_bot": False, "first_name": "X"}, "text": text,
           "reply_to_message": {"message_id": CARD, "from": {"id": 1, "is_bot": True, "username": "eblsu_bot"}, "chat": {"id": CHAT, "type": "supergroup"}, "text": "карточка"}}}
    req("POST", "/functions/v1/tg-bot", upd, headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET})
reply_card("долгая была", 4300, who=901)
check("«долгая была» ответом на карточку — долгая, строкой в карточке (ответ Дена)",
      int(sql(f"select duration_min from visits where id = {vid}")) > 150 and "Ден" in sql(f"select coalesce(long_note, '') from bot_posts where visit_id = {vid}"))
sql(f"update visits set duration_min = 60 where id = {vid}")
sql(f"update bot_posts set long_note = null where visit_id = {vid}")
reply_card("Долгая - куда про нее писать?", 4302, who=901)
check("«Долгая - куда про нее писать?» ответом на карточку — тоже долгая (30.09 Ден так написал, бот промолчал)",
      int(sql(f"select duration_min from visits where id = {vid}")) > 150)
sql(f"update visits set duration_min = 60 where id = {vid}")
sql(f"update bot_posts set long_note = null where visit_id = {vid}")
reply_card("нет, не долгая, экспресс", 4303, who=901)
check("«нет, не долгая» ответом на карточку — не долгая", int(sql(f"select duration_min from visits where id = {vid}")) == 60)
reply_card("https://yandex.ru/maps/?pt=37.6176,55.7558&z=16", 4301)
check("ссылка ответом на ту же карточку — это про точку: вопрос закрыт", sql(f"select geo_msg is null from bot_posts where visit_id = {vid}") == "t")
sql(f"update visits set status = 'ok', moderated_by = (select id from players where nick = 'Витёк') where id = {vid}")
check("решение Комиссии — строкой в карточке, с очками", wait(f"select left(coalesce(verdict_text, ''), 11) from bot_posts where visit_id = {vid}", "👍 Засчитано"),
      sql(f"select verdict_text from bot_posts where visit_id = {vid}"))
# реакция «засчитано» — 👍, у Лехи своя — 🤓 (27.10): на пост и карточку
def got_react(mid, emoji):
    for _ in range(40):
        if any(m == "setMessageReaction" and int(p.get("message_id") or 0) == mid and (p.get("reaction") or [{}])[0].get("emoji") == emoji for m, p in TELEGRAM.calls): return True
        time.sleep(0.25)
    return False
check("засчитали поход Лехи — на посте и карточке 🤓, а не 👍", got_react(4241, "🤓") and got_react(CARD, "🤓"))
sql(f"delete from visits where id = {vid}")
vid = sql("insert into visits (bath_id, entered_at, duration_min, created_by, source) select 5, now() - interval '3 hours', 60, id, 'bot' from players where nick = 'Ден' returning id").splitlines()[0]
sql(f"insert into visit_players (visit_id, player_id) select {vid}, id from players where nick = 'Ден'")
sql(f"insert into bot_posts (visit_id, chat_id, source_msg, card_msg, bath_id, card_text) values ({vid}, {CHAT}, 4245, 4246, 5, 'Ушло в Комиссию ✅')")
sql(f"update visits set status = 'ok', moderated_by = (select id from players where nick = 'Витёк') where id = {vid}")
check("засчитали поход Дена — как раньше, 👍", got_react(4245, "👍") and got_react(4246, "👍"))
sql(f"delete from visits where id = {vid}")

print("Поход поправили — у Комиссии и в карточке свежая сводка")
vid = sql("insert into visits (bath_id, entered_at, duration_min, created_by, source) select 5, now() - interval '1 hour', 60, id, 'bot' from players where nick = 'Леха' returning id").splitlines()[0]
sql(f"insert into visit_players (visit_id, player_id) select {vid}, id from players where nick = 'Леха'")
sql(f"insert into bot_notifications (visit_id, chat_id, message_id, text) values ({vid}, {ME}, 1, 'старая сводка: 👥 один')")
sql(f"insert into bot_posts (visit_id, chat_id, source_msg, card_msg, bath_id, card_text) values ({vid}, {CHAT}, 6001, 6002, 5, E'Ушло в Комиссию ✅ <b>Леха</b>\\n\\nстарая сводка')")
sql(f"insert into visit_players (visit_id, player_id) select {vid}, id from players where nick = 'Ден'")   # как «добавь Дена в заявку»
check("добавили Дена — сообщение Комиссии обновилось", wait(f"select position('👥 Ден' in text) > 0 from bot_notifications where visit_id = {vid}", "t"),
      sql(f"select text from bot_notifications where visit_id = {vid}"))
# карточку бот правит следом за сообщением Комиссии — ждём и её (30.10: читали сразу и успевали раньше бота)
fresh_card = wait(f"select card_text like 'Ушло в Комиссию ✅%' and position('👥 Ден' in card_text) > 0 and position('старая' in card_text) = 0 "
                  f"from bot_posts where visit_id = {vid}", "t")
card_text = sql(f"select card_text from bot_posts where visit_id = {vid}")
check("и карточка в чате: шапка та же, сводка свежая", fresh_card and card_text.startswith("Ушло в Комиссию ✅") and "👥 Ден" in card_text and "старая" not in card_text, card_text)
sql(f"update visits set duration_min = 180 where id = {vid}")
check("поменяли длительность — у Комиссии «долгая»", wait(f"select position('долгая' in text) > 0 from bot_notifications where visit_id = {vid}", "t"))
sql(f"delete from visits where id = {vid}")

print("Итоги недели")
dry = lambda: req("GET", "/functions/v1/week-results?dry=")[1]
wk = dry()
check("итоги недели: места и очки как в движке (делёжка мест — среднее)", wk.get("week") and all("place" in r and "pts" in r for r in wk.get("rows", [])), wk.get("rows", [])[:3])
vid = sql("insert into visits (bath_id, entered_at, duration_min, created_by, source) select 5, now(), 60, id, 'bot' from players where nick = 'Леха' returning id").splitlines()[0]
sql(f"insert into visit_players (visit_id, player_id) select {vid}, id from players where nick = 'Леха'")
check("поход этой недели на проверке — итоги ждут решения Комиссии", dry()["waiting"]["visits"] >= 1, dry()["waiting"])
sql(f"update visits set status = 'ok', moderated_by = (select id from players where nick = 'Витёк') where id = {vid}")
check("решили — ждать нечего", dry()["waiting"]["visits"] == 0, dry()["waiting"])
sql(f"delete from visits where id = {vid}")
import pathlib, stub, urllib.error, urllib.request
# wasm для картинки функция берёт с npm-CDN — на стенде из заглушки (тот же файл из кэша npm), на бою с jsDelivr
wr = (pathlib.Path(__file__).resolve().parent.parent / "supabase/functions/week-results/index.ts").read_text()
ver = re.search(r'"npm:@resvg/resvg-wasm@([\d.]+)"', wr)[1]
check("wasm для картинки — той же версии, что библиотека resvg в import", f"/@resvg/resvg-wasm@{ver}/index_bg.wasm" in wr, ver)
try:
    wasm_url = f"https://cdn.jsdelivr.net/npm/@resvg/resvg-wasm@{ver}/index_bg.wasm"
    cdn = urllib.request.urlopen(urllib.request.Request(wasm_url, method="HEAD"), timeout=8)
    size = int(cdn.headers.get("Content-Length") or -1)
    if size < 0:   # jsDelivr бывает отвечает на HEAD без Content-Length (28.09) — тогда меряем сам файл
        size = len(urllib.request.urlopen(wasm_url, timeout=30).read())
    local_wasm = stub.npm_file(f"@resvg/resvg-wasm@{ver}/index_bg.wasm") or b""
    check("[сеть] боевой адрес wasm на jsDelivr отвечает, файл того же размера, что у заглушки",
          cdn.status == 200 and size == len(local_wasm), (size, len(local_wasm)))
except (urllib.error.URLError, OSError) as e:
    print(f"  – пропущено [сеть]: jsDelivr сейчас недоступен ({getattr(e, 'code', None) or getattr(e, 'reason', None) or e})")
png = urllib.request.urlopen(urllib.request.Request(f"{API}/functions/v1/week-results?render=", headers={"apikey": KEY, "Authorization": f"Bearer {KEY}"}), timeout=120).read()
check("картинка итогов — PNG 1080×1350", png[:8] == b"\x89PNG\r\n\x1a\n" and int.from_bytes(png[16:20], "big") == 1080 and int.from_bytes(png[20:24], "big") == 1350, len(png))

print("Заявка «это я» — через бота")
NEW1, NEW2, NEW3 = 903, 904, 905
sql(f"delete from player_accounts where tg_id in ({NEW1}, {NEW2}, {NEW3})")
sql("delete from bot_sessions")
for tg, name in ((NEW1, "Хвост Тест"), (NEW2, "Даня Тест"), (NEW3, "Фил Тест")):
    sql(f"insert into player_accounts (tg_id, tg_username, tg_name) values ({tg}, 'new{tg}', '{name}')")
acc = lambda tg: sql(f"select id from player_accounts where tg_id = {tg}")
def wait(q, want):
    # триггер → pg_net → функция → правка: сразу после перезапуска supabase functions serve или на занятом стенде это
    # бывает дольше 20 с (30.09, 07.10 и 16.10 так останавливалась выкладка) — ждём до 40 с, проверка та же
    for _ in range(100):
        if sql(q) == want: return True
        time.sleep(0.4)
    return False
check("ника нет — пост не запоминается, бот советует выбрать ник на сайте", post("@eblsu_bot Василевские 2ч", 60, who=NEW1) is None)
sql(f"update player_accounts set claimed_nick = 'Хвост' where tg_id = {NEW1}")
check("выбрал ник на сайте — заявка ушла Комиссии", wait(f"select nick from claim_notices where account_id = '{acc(NEW1)}'", "Хвост"))
check("о той же заявке второй раз Комиссии не пишет", req("POST", f"/functions/v1/tg-bot?claim={acc(NEW1)}", {})[1] == {"notified": False})
st = post("@eblsu_bot Василевские 2ч с Деном", 61, who=NEW1)
check("пост до подтверждения ника запомнен, а не выброшен", (st or {}).get("stash", {}).get("message_id") == 61, st)
press(f"cl:{acc(NEW1)}", 901, mid=62)   # Ден — не Комиссия
check("чужой кнопкой ник не привязать", sql(f"select player_id is null from player_accounts where tg_id = {NEW1}") == "t")
press(f"cl:{acc(NEW1)}", ME, mid=63)    # Леха — Комиссия
check("Комиссия подтвердила кнопкой — аккаунт привязан", sql(f"select p.nick from player_accounts a join players p on p.id = a.player_id where a.tg_id = {NEW1}") == "Хвост")
st = json.loads(sql(f"select state from bot_sessions where tg_id = {NEW1}") or "null") or {}
check("отложенный пост стал карточкой: автор, баня, компания, исходный пост",
      st.get("authorNick") == "Хвост" and st.get("bathName") == "Василевские" and nicks(st.get("company", [])) == {"Ден"} and st.get("source") == 61, st)
check("уведомление Комиссии погашено", sql(f"select count(*) from claim_notices where account_id = '{acc(NEW1)}'") == "0")
sql(f"update player_accounts set claimed_nick = 'Даня' where tg_id = {NEW2}")
# заявка доходит до Комиссии через триггер и pg_net — на медленном стенде дольше; «Отказать» жмём, только когда она пришла,
# и ждём результат так же, как соседние проверки (05.11: дважды за день останавливало выкладку)
check("вторая заявка дошла до Комиссии", wait(f"select nick from claim_notices where account_id = '{acc(NEW2)}'", "Даня"))
press(f"cn:{acc(NEW2)}", ME, mid=64)
check("«Отказать» — заявка снята, аккаунт не привязан",
      wait(f"select coalesce(claimed_nick, '') || '|' || (player_id is null) from player_accounts where tg_id = {NEW2}", "|true"))
sql(f"update player_accounts set claimed_nick = 'Фил' where tg_id = {NEW3}")
wait(f"select nick from claim_notices where account_id = '{acc(NEW3)}'", "Фил")
post("@eblsu_bot Василевские 3ч", 65, who=NEW3)
sql(f"update player_accounts set player_id = (select id from players where nick = 'Фил'), claimed_nick = null where tg_id = {NEW3}")
check("подтвердили на сайте — отложенный пост тоже становится карточкой", wait(f"select state->>'authorNick' from bot_sessions where tg_id = {NEW3}", "Фил"))
sql(f"delete from player_accounts where tg_id in ({NEW1}, {NEW2}, {NEW3})")
sql("delete from bot_sessions")

print("«@eblany» — позвать всех")
sql(f"delete from chat_members where chat_id = {CHAT}")
sql(f"delete from rollcalls where chat_id = {CHAT}")
sql(f"insert into chat_members (chat_id, tg_id) values ({CHAT}, {ME}), ({CHAT}, 901), ({CHAT}, 902), ({CHAT}, 908), ({CHAT}, 910)")
sql("delete from bot_sessions")
calls = lambda: sql(f"select count(*) from rollcalls where chat_id = {CHAT}")
from local import TELEGRAM
seen = len(TELEGRAM.calls)
check("«@eblany …» — бот зовёт всех, а не заводит черновик похода", post("@eblany погнали в Сандуны к 19", 70) is None and calls() == "1")
sent = [p for m, p in TELEGRAM.calls[seen:] if m == "sendMessage" and int(p.get("chat_id") or 0) == CHAT]
txt = sent[0].get("text", "") if sent else ""
check("ответ на сообщение: «Ебланы, общий сбор!» и ссылка на него, текст автора не повторяем",
      len(sent) == 1 and (sent[0].get("reply_parameters") or {}).get("message_id") == 70 and "Ебланы, общий сбор!" in txt
      and 'href="https://t.me/c/1234567890/70"' in txt and "погнали" not in txt, sent)
check("отметки: ник лиги у привязанных, имя из Telegram у остальных; автора не отмечает",
      '<a href="tg://user?id=901">Ден</a>' in txt and '<a href="tg://user?id=908">Участник908</a>' in txt and "id=900" not in txt, txt)
check("вышедшего из чата не отмечает и забывает", "id=902" not in txt and sql(f"select count(*) from chat_members where chat_id = {CHAT} and tg_id = 902") == "0")
check("имя из Telegram запомнено — второй раз не спрашивает", sql(f"select name from chat_members where chat_id = {CHAT} and tg_id = 908") == "Участник908")
check("Telegram попросил подождать — отметка всё равно есть, «участник» вместо имени (не человечек)",
      '<a href="tg://user?id=910">участник</a>' in txt and "🧖" not in txt, txt)
check("сообщение сбора запомнено — его можно поправить", sql(f"select cardinality(msgs) from rollcalls where chat_id = {CHAT}") == "1")
def edited(name):
    for _ in range(60):   # имя бот дозаполняет фоном с паузами на 429 — 15 с на занятом стенде не хватало (08.10)
        if any(m == "editMessageText" and name in (p.get("text") or "") for m, p in TELEGRAM.calls[seen:]): return True
        time.sleep(0.5)
    return False
check("имя узнали фоном — бот поправил своё сообщение, без нового", edited("Участник910")
      and sql(f"select name from chat_members where chat_id = {CHAT} and tg_id = 910") == "Участник910"
      and len([1 for m, p in TELEGRAM.calls[seen:] if m == "sendMessage" and int(p.get("chat_id") or 0) == CHAT]) == 1)
rc = sql(f"select id from rollcalls where chat_id = {CHAT}")
check("?rollfix=<id> — поправить вручную (безопасно повторять)", req("POST", f"/functions/v1/tg-bot?rollfix={rc}", {})[1] == {"fixed": True})
check("с отметкой бота — тоже сбор, не пост про баню", post("@eblsu_bot @eblany Василевские с Деном", 71, who=901) is None)
check("второй сбор в течение 10 минут — не зовёт (спам)", calls() == "1")
check("в личке «@eblany» ничего не зовёт", post("@eblany", 72, chat=ME, chat_type="private") is None and calls() == "1")
def service(mid, **extra):
    upd = {"update_id": mid, "message": {"message_id": mid, "date": int(time.time()), "chat": {"id": CHAT, "type": "supergroup"},
           "from": {"id": 901, "is_bot": False, "first_name": "Ден"}, **extra}}
    assert req("POST", "/functions/v1/tg-bot", upd, headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET})[0] == 200
service(73, new_chat_members=[{"id": 906, "is_bot": False, "first_name": "Новенький"}, {"id": 907, "is_bot": True, "first_name": "Бот"}])
check("вошёл в чат — бот его запомнил (ботов не запоминает)",
      sql(f"select string_agg(tg_id || ':' || coalesce(name, ''), ',' order by tg_id) from chat_members where chat_id = {CHAT} and tg_id in (906, 907)") == "906:Новенький")
service(74, left_chat_member={"id": 906, "is_bot": False, "first_name": "Новенький"})
check("вышел из чата — забыт", sql(f"select count(*) from chat_members where chat_id = {CHAT} and tg_id = 906") == "0")
sql(f"delete from chat_members where chat_id = {CHAT}")
sql(f"delete from rollcalls where chat_id = {CHAT}")

print("Фото из походов")
# фото кладёт бот, файлы перекачивает функция photos: из Telegram (заглушка) в бакет Яндекса (заглушка, TELEGRAM.s3)
from local import TELEGRAM
sql("""update settings set value = '"http://supabase_kong_ebl:8000/functions/v1"' where key = 'functions_url'""")
sql("delete from bot_sessions")
sql("delete from visit_photos")
sql("delete from visits where source = 'bot' and created_at > now() - interval '1 day' and created_by in (select id from players where nick in ('Леха', 'Ден'))")
sql("delete from player_accounts where tg_id = 909")
sql("insert into player_accounts (player_id, tg_id, tg_username) select id, 909, 'shurik_tg' from players where nick='Шурик'")

def photo(mid, fid, caption=None, album=None, who=ME, chat=CHAT, chat_type="supergroup", reply_to=None):
    """Фото в Telegram — сразу в четырёх размерах, как присылает настоящий (90, 320, 1280, 2560 px)."""
    sizes = [{"file_id": f"photo-{fid}-{n}", "file_unique_id": f"u-{fid}-{n}", "width": w, "height": w * 3 // 4}
             for n, w in (("s", 90), ("m", 320), ("y", 1280), ("w", 2560))]
    msg = {"message_id": mid, "date": now(), "chat": {"id": chat, "type": chat_type},
           "from": {"id": who, "is_bot": False, "first_name": "X"}, "photo": sizes}
    if caption is not None:
        msg["caption"] = caption
        msg["caption_entities"] = [{"type": "mention" if m.group()[0] == "@" else "hashtag", "offset": m.start(), "length": len(m.group())}
                                   for m in re.finditer(r"[@#]\w+", caption)]
    if album:
        msg["media_group_id"] = album
    if reply_to:
        msg["reply_to_message"] = {"message_id": reply_to, "chat": msg["chat"], "from": {"id": 1, "is_bot": True, "username": "eblsu_bot"}}
    s, _ = req("POST", "/functions/v1/tg-bot", {"update_id": mid, "message": msg}, headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET})
    assert s == 200, s

n_photos = lambda where: int(sql(f"select count(*) from visit_photos where {where}"))
reacted = lambda mid, emoji: any(m == "setMessageReaction" and int(p.get("message_id") or 0) == mid
                                 and (p.get("reaction") or [{}])[0].get("emoji") == emoji for m, p in TELEGRAM.calls)
# альбом приходит тремя сообщениями почти одновременно, подпись — у одного
with ThreadPoolExecutor(3) as ex:
    list(ex.map(lambda a: photo(*a), [(201, "b", None, "alb1"), (200, "a", "@eblsu_bot Василевские с Деном", "alb1"), (202, "c", None, "alb1")]))
st = state()
check("альбом с подписью — все три фото в черновике, в карточке «📷 3»", n_photos(f"draft_msg = 200 and visit_id is null and tg_from = {ME}") == 3
      and st.get("hasPhotos") and st.get("photos") == 3, st)
check("берём размер до 1600 px и превью от 320 px", sql("select string_agg(distinct w || 'x' || h || ':' || (tg_thumb_id like '%-m'), ',') from visit_photos where draft_msg = 200") == "1280x960:true")
photo(203, "x", None, "alb-x", who=901)
check("чужой альбом без подписи бот не хранит", n_photos("tg_album = 'alb-x'") == 0)
card("send", cid="ph1")
vid = sql(f"select max(v.id) from visits v join players p on p.id = v.created_by where p.nick = 'Леха' and v.source = 'bot'")
check("«В Комиссию» — фото черновика ушли в поход", n_photos(f"visit_id = {vid}") == 3 and n_photos("visit_id is null") == 0)
cardmsg = sql(f"select card_msg from bot_posts where visit_id = {vid}")
check("в карточке похода — «📷 3 фото»", "📷 3 фото" in sql(f"select card_text from bot_posts where visit_id = {vid}"))
def wait_ready(n):
    for i in range(80):
        if n_photos(f"visit_id = {vid} and ready") == n: return True
        # через 15 с — повтор, как у расписания ebl-photos-sync на бою: сразу после перезапуска supabase functions serve
        # первая перекачка на стенде бывает неудачной (28.09 и 30.09 так падала выкладка)
        if i == 30: req("POST", "/functions/v1/photos?sync=all", {})
        time.sleep(0.5)
    return False
check("файлы перекачаны в бакет сами (триггер → функция photos)", wait_ready(3), sql(f"select string_agg(tries || '', ',') from visit_photos where visit_id = {vid}"))
keys = sql(f"select string_agg(key, ',') from visit_photos where visit_id = {vid}").split(",")
objs = [TELEGRAM.s3.get(f"ebl-photos/{k}{sfx}.jpg") for k in keys for sfx in ("", "_s")]
check("в бакете большое фото и превью, JPEG, кэш навсегда",
      all(o and o["body"][:2] == b"\xff\xd8" and o["type"] == "image/jpeg" and "immutable" in (o["cache"] or "") for o in objs), [bool(o) for o in objs])
check("ключ файла — 32 случайных символа", all(re.fullmatch(r"[0-9a-f]{32}", k) for k in keys), keys)
photo(204, "d", reply_to=int(cardmsg))
check("фото ответом на карточку похода — в поход, 👍, «📷 4 фото»", n_photos(f"visit_id = {vid}") == 4 and reacted(204, "👍")
      and "📷 4 фото" in sql(f"select card_text from bot_posts where visit_id = {vid}"))
photo(205, "e", reply_to=int(cardmsg), who=909)
check("кто не был в походе — фото не кладёт (🤔)", n_photos(f"visit_id = {vid}") == 4 and reacted(205, "🤔"))
photo(206, "d", reply_to=int(cardmsg))
check("то же фото второй раз не ложится", n_photos(f"visit_id = {vid}") == 4)
seen = len(TELEGRAM.calls)
photo(207, "g", chat=901, chat_type="private", who=901)
check("фото в личку — в свой последний поход (Ден был в компании), подтверждение в личке",
      n_photos(f"visit_id = {vid}") == 5 and any(m == "sendMessage" and "Приложил к походу" in (p.get("text") or "") for m, p in TELEGRAM.calls[seen:]))
photo(208, "h", "@eblsu_bot Василевские с Лехой", who=901)
st = state(901)
check("пост про уже отмеченный поход — бот говорит, что он есть", (st.get("dup") or {}).get("id") == int(vid), st)
card("dx", who=901, cid="ph2")
check("«Не отмечаю» — фото этого поста ушли в тот поход", n_photos(f"visit_id = {vid}") == 6 and n_photos("visit_id is null") == 0)
photo(209, "i", "Сандуны", chat=ME, chat_type="private")
check("фото с новой баней в личке — черновик с фото", n_photos(f"draft_msg = 209 and visit_id is null") == 1)
post("/cancel", 210, chat=ME, chat_type="private")
check("черновик отменили — его фото удалены", n_photos(f"tg_from = {ME} and visit_id is null") == 0)
photo(211, "j", "#баня Сандуны с Деном")
check("фото с подписью «#баня …» — черновик с фото (в подписи к фото ники не подсказываются)", n_photos("draft_msg = 211 and visit_id is null") == 1)
post("/cancel", 212, chat=ME, chat_type="private")
sql("delete from bot_sessions")
check("гость фото походов не видит", req("GET", "/rest/v1/visit_photos?select=id")[1] in ([], None) or req("GET", "/rest/v1/visit_photos?select=id")[0] in (401, 403))
sql(f"delete from visits where id = {vid}")
check("удалили поход — строки фото удалены с ним", n_photos(f"visit_id = {vid}") == 0)
sql("delete from player_accounts where tg_id = 909")
sql("delete from bot_sessions")

print("Страна и регион по точке — только по координатам")
# геокодер (заглушка) знает точку Москвы из тестов, остальное — «Unable to geocode», как когда OpenStreetMap отказывает серверу;
# по соседним баням страну и регион не угадываем (решение Лехи 30.09) — пусто и пометка Комиссии, ночью спросим снова
known_b = sql("insert into baths (name, country, region, lat, lng, precision, status) values ('Тест-опорная', 'Тестовия', 'Тестовая обл', 44.5, 40.5, 'exact', 'ok') returning id").splitlines()[0]
near_b = sql("insert into baths (name, lat, lng, precision, status) values ('Тест-рядом', 44.55, 40.6, 'exact', 'ok') returning id").splitlines()[0]
msk_b = sql("insert into baths (name, lat, lng, precision, status) values ('Тест-Москва', 55.7558, 37.6176, 'exact', 'ok') returning id").splitlines()[0]
fill = lambda mode, b: req("GET", f"/functions/v1/tg-bot?fillplaces={mode}&id={b}")[1]
pv = sql(f"insert into visits (bath_id, entered_at, duration_min, created_by, source) select {msk_b}, now() - interval '1 hour', 60, id, 'bot' from players where nick = 'Леха' returning id").splitlines()[0]
sql(f"insert into visit_players (visit_id, player_id) select {pv}, id from players where nick = 'Леха'")
sql(f"insert into bot_notifications (visit_id, chat_id, message_id, text) values ({pv}, {ME}, 1, 'старое')")
req("POST", f"/functions/v1/tg-bot?refresh={pv}", {})
note_text = lambda: sql(f"select text from bot_notifications where visit_id = {pv}")
check("у бани нет региона — Комиссии в уведомлении пометка «регион пока не определён»", "Регион бани пока не определён" in note_text(), note_text())
r = fill("dry", msk_b)
check("?fillplaces=dry — страна и регион по координатам (геокодер), ничего не записывая",
      (r.get("filled") or [{}])[0].get("country") == "Россия" and (r.get("filled") or [{}])[0].get("region") == "Москва"
      and sql(f"select coalesce(region, '') from baths where id = {msk_b}") == "", r)
fill("1", msk_b)
check("?fillplaces=1 — записал", sql(f"select country || '/' || region from baths where id = {msk_b}") == "Россия/Москва")
check("регион появился — пометка у Комиссии ушла (уведомление обновилось само)", "Регион бани пока не определён" not in note_text(), note_text())
r = fill("1", near_b)
check("геокодер не ответил — по соседней бане (в 10 км) регион не угадываем, оставляем пустым", r.get("filled") == []
      and sql(f"select coalesce(region, '') || coalesce(country, '') from baths where id = {near_b}") == "", r)
check("не ответил — следующая попытка через ~30 минут (очередь повторов)",
      sql(f"select tries || ':' || (next_at between now() + interval '20 minutes' and now() + interval '30 minutes') from bath_place_tries where bath_id = {near_b}") == "1:true")
# остальные бани без региона на стенде (хвосты прошлых тестов) — не сейчас, чтобы запуск по расписанию был быстрым
sql(f"insert into bath_place_tries (bath_id, tries, next_at) select id, 1, now() + interval '1 day' from baths where precision = 'exact' "
    f"and lat is not null and (country is null or region is null) and id <> {near_b} on conflict do nothing")
r = req("GET", "/functions/v1/tg-bot?fillplaces=1")[1]
check("по расписанию раньше срока баню не спрашивает", all(f.get("id") != int(near_b) for f in r.get("filled") or [])
      and sql(f"select tries from bath_place_tries where bath_id = {near_b}") == "1", r)
check("определилась — строка повторов удалена", sql(f"select count(*) from bath_place_tries where bath_id = {msk_b}") == "0")
sql(f"delete from visits where id = {pv}")
sql(f"delete from baths where id in ({known_b}, {near_b}, {msk_b})")
# функциям Supabase настоящий геокодер не отвечает (их адреса у него в блоке) — запасной путь через сервер базы (pg_net)
gid = sql("select public.geo_reverse(55.7558, 37.6176)")
def geo_answer():
    for _ in range(30):
        r = sql(f"select status || '|' || left(content, 400) from public.geo_result({gid})")
        if r: return r
        time.sleep(0.3)
    return ""
ga = geo_answer()
check("геокодер через сервер базы (geo_reverse → geo_result) отвечает по координатам", ga.startswith("200|") and "Москва" in ga, ga)

print("Цифра цены — в личке у автора, личка закрыта — в чате")
pbath = sql("insert into baths (name, country, region, status) values ('Тестценабаня', 'Россия', 'Москва', 'ok') returning id").splitlines()[0]
sql("delete from bot_sessions")
case("@eblsu_bot Тестценабаня один", 93)
for d in ("ap", "pw:any"):
    card(d, cid=f"pd{d}")
seen = len(TELEGRAM.calls)
card("pc:RUB", cid="pdc")
dm = [p for m, p in TELEGRAM.calls[seen:] if m == "sendMessage" and int(p.get("chat_id") or 0) == ME]
grp = [p for m, p in TELEGRAM.calls[seen:] if m == "sendMessage" and int(p.get("chat_id") or 0) == CHAT]
check("черновик в чате: цифру цены бот спрашивает у автора в личке, в чат ничего нового",
      len(dm) == 1 and "Сколько стоил вход" in dm[0].get("text", "") and not grp and state().get("priceInDm") is True, (dm, grp))
data, texts = card_kb()
check("ждём цифру — в карточке «Без цены»", "pn" in data and "Без цены" in texts, texts)
seen = len(TELEGRAM.calls)
card("send", cid="pds")
ans = [p for m, p in TELEGRAM.calls[seen:] if m == "answerCallbackQuery" and p.get("callback_query_id") == "pds"]
check("цифру ещё не прислали — «В Комиссию» не отправляет, а просит цифру в личке или «Без цены»",
      state().get("awaitPriceFor") == "price" and ans and "в личке" in ans[0].get("text", "") and "Без цены" in ans[0].get("text", ""), (ans, state()))
seen = len(TELEGRAM.calls)
post("1500", 94, chat=ME, chat_type="private")
st = state()
check("цифра в личке — цена в черновике, карточка в чате обновилась", st.get("price") == 1500 and not st.get("awaitPriceFor")
      and any(m == "editMessageText" and int(p.get("chat_id") or 0) == CHAT and "1500" in (p.get("text") or "") for m, p in TELEGRAM.calls[seen:]), st)
# 01.11: Шурик ответил «14,4€» — бот принял это за новый поход («в какой бане парились?»). Знак валюты — тоже цена
sql("delete from bot_sessions")
case("@eblsu_bot Тестценабаня один", 97)
for d in ("ap", "pw:any", "pc:EUR"):
    card(d, cid=f"pe{d}")
card_before = state().get("card")
post("14,4€", 98, chat=ME, chat_type="private")
st = state()
check("цифра со знаком валюты («14,4€») — тоже цена, а не новый поход", st.get("price") == 14.4 and st.get("card") == card_before and not st.get("awaitPriceFor"), st)
sql("delete from bot_sessions")
case("@eblsu_bot Тестценабаня один", 99)
for d in ("ap", "pw:any", "pc:RUB"):
    card(d, cid=f"pr{d}")
post("1 500 ₽", 100, chat=ME, chat_type="private")
check("«1 500 ₽» — 1500", state().get("price") == 1500, state())
sql("delete from bot_sessions")
sql("delete from player_accounts where tg_id = 911")
sql("insert into player_accounts (player_id, tg_id, tg_username) select id, 911, 'closed_dm' from players where nick = 'Фил'")
post("@eblsu_bot Тестценабаня один", 95, who=911)
for d in ("ap", "pw:any"):
    card(d, who=911, cid=f"pf{d}")
seen = len(TELEGRAM.calls)
card("pc:RUB", who=911, cid="pfc")
st = state(911)
grp = [p for m, p in TELEGRAM.calls[seen:] if m == "sendMessage" and int(p.get("chat_id") or 0) == CHAT]
check("личка закрыта — спрашиваем в чате ответом на карточку: «Личка закрыта — спрашиваю тут»",
      len(grp) == 1 and "Личка закрыта" in grp[0].get("text", "") and (grp[0].get("reply_parameters") or {}).get("message_id") == st.get("card")
      and st.get("awaitPriceMsg") and not st.get("priceInDm"), (grp, st))
qid = st.get("awaitPriceMsg")
seen = len(TELEGRAM.calls)
upd = {"update_id": 9600, "message": {"message_id": 96, "date": now(), "chat": {"id": CHAT, "type": "supergroup"},
       "from": {"id": 911, "is_bot": False, "first_name": "Фил"}, "text": "800",
       "reply_to_message": {"message_id": qid, "from": {"id": 1, "is_bot": True, "username": "eblsu_bot"}, "chat": {"id": CHAT, "type": "supergroup"}, "text": "Личка закрыта"}}}
req("POST", "/functions/v1/tg-bot", upd, headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET})
st = state(911)
check("ответ цифрой в чате — цена в черновике, вопрос бота удалён (чат чистый)", st.get("price") == 800
      and any(m == "deleteMessage" and int(p.get("message_id") or 0) == qid for m, p in TELEGRAM.calls[seen:]), st)
card("ab", who=911, cid="pfb")
qid = state(911).get("awaitPriceMsg")
seen = len(TELEGRAM.calls)
card("pn", who=911, cid="pfn")
st = state(911)
check("«Без цены пива» — цифру не ждём, цена входа осталась, вопрос в чате удалён",
      not st.get("awaitPriceFor") and st.get("beerPrice") is None and st.get("price") == 800
      and any(m == "deleteMessage" and int(p.get("message_id") or 0) == qid for m, p in TELEGRAM.calls[seen:]), st)
sql("delete from bot_sessions")
sql("delete from player_accounts where tg_id = 911")
sql(f"delete from baths where id = {pbath}")

print("Поменяли тип бани — бот обновил свои сообщения")
tb = sql("insert into baths (name, country, region, type, status) values ('Тестсменатипа', 'Россия', 'Москва', 'spa', 'ok') returning id").splitlines()[0]
tv = sql(f"insert into visits (bath_id, entered_at, duration_min, created_by, source, status, moderated_by, moderated_at) select {tb}, now() - interval '2 hours', 60, id, 'bot', 'ok', "
         f"(select id from players where nick = 'Витёк'), now() from players where nick = 'Леха' returning id").splitlines()[0]
sql(f"insert into visit_players (visit_id, player_id) select {tv}, id from players where nick = 'Леха'")
req("POST", "/functions/v1/recompute", {})
sql(f"insert into bot_posts (visit_id, chat_id, source_msg, card_msg, bath_id, card_text, verdict_text) values ({tv}, {CHAT}, 7101, 7102, {tb}, "
    f"E'Ушло в Комиссию ✅ <b>Леха</b>\\n\\nстарая сводка: 🏷 Хуитнес', '👍 Засчитано — Витёк: Леха +1')")
sql(f"update baths set type = 'public' where id = {tb}")
def wait_long(q, want):   # триггер → tg-bot?bath → пересчёт таблицы → правка карточки: несколько секунд, на занятом стенде — дольше
    for _ in range(90):
        if sql(q) == want: return True
        time.sleep(0.5)
    return False
check("Комиссия поменяла тип — в карточке поста «Общественная», а строка решения — с пересчитанными очками (02.10 висели «Хуитнес» и «+5»)",
      wait_long(f"select position('Общественная' in card_text) > 0 and verdict_text <> '👍 Засчитано — Витёк: Леха +1' from bot_posts where visit_id = {tv}", "t"),
      sql(f"select card_text || ' | ' || verdict_text from bot_posts where visit_id = {tv}"))
sql(f"delete from visits where id = {tv}")
sql(f"delete from baths where id = {tb}")

print("Точка бани: ссылка Google на место без координат, «название, город, страна»")
# 07.10 бот не принял у Шурика ни maps.app.goo.gl (раскрывается в /maps/place/<название, адрес> без координат), ни текст
gb = sql("insert into baths (name, status) values ('Тест-Банско', 'ok') returning id").splitlines()[0]
gv = sql(f"insert into visits (bath_id, entered_at, duration_min, created_by, source) select {gb}, now() - interval '1 hour', 60, id, 'bot' from players where nick = 'Шурик' returning id").splitlines()[0]
sql(f"insert into visit_players (visit_id, player_id) select {gv}, id from players where nick = 'Шурик'")
sql(f"insert into bot_posts (visit_id, chat_id, source_msg, card_msg, bath_id, card_text, geo_msg, geo_at) values ({gv}, {CHAT}, 8101, 8102, {gb}, 'Ушло в Комиссию ✅', 8102, now())")
sql("delete from player_accounts where tg_id = 909")
sql("insert into player_accounts (player_id, tg_id, tg_username) select id, 909, 'shurik_tg' from players where nick='Шурик'")
def reply_geo(text, mid):
    upd = {"update_id": 9100 + mid, "message": {"message_id": mid, "date": now(), "chat": {"id": CHAT, "type": "supergroup"},
           "from": {"id": 909, "is_bot": False, "first_name": "Шурик"}, "text": text,
           "reply_to_message": {"message_id": 8102, "from": {"id": 1, "is_bot": True, "username": "eblsu_bot"}, "chat": {"id": CHAT, "type": "supergroup"}, "text": "карточка"}}}
    req("POST", "/functions/v1/tg-bot", upd, headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET})
point = lambda: sql(f"select coalesce(round(lat::numeric, 4)::text, '') || ',' || coalesce(round(lng::numeric, 4)::text, '') from baths where id = {gb}")
reply_geo("Центр, Банско, Болгария", 81)
check("«название, город, страна», а нашёлся только город целиком — точку не ставим (не центр Банско)", point() == ",", point())
reply_geo("https://www.google.com/maps/place/St+George+Ski+and+Holiday+Hotel,+12+Asanitsa+Str,+2770+Bansko,+Bulgaria/data=!4m2!3m1!1s0x14abac26e09ef345:0x911eb2af96e46f1f", 82)
check("ссылка Google на место без координат — точка по адресу из ссылки (улица и город, если весь адрес не нашёлся)", point() == "41.8296,23.4734", point())
sql(f"update baths set lat = null, lng = null, precision = null where id = {gb}")
sql(f"update bot_posts set geo_msg = 8102, geo_at = now() where visit_id = {gv}")
# 30.10: турецкий адрес — первой частью название дома («Yinsa Apartmanı»), улица — «2 Nolu Park Sokak NO:1/1»; её знает только Photon
sql(f"update baths set lat = null, lng = null, precision = null where id = {gb}")
sql(f"update bot_posts set geo_msg = 8102, geo_at = now() where visit_id = {gv}")
reply_geo("https://www.google.com/maps/place/Elite+CLUB+SPA+Center+Rize,+Yinsa+Apartman%C4%B1,+Piri%C3%A7elebi,+2+Nolu+Park+Sokak+NO:1%2F1,+53020+Rize+Merkez%2FRize,+%D0%A2%D1%83%D1%80%D1%86%D0%B8%D1%8F/data=!4m2!3m1!1s0x40667ae6672e9957:0xbef0923dd3c00062", 83)
check("ссылка Google на место в Турции — улица по слову Sokak, а не название дома; нашёл Photon, когда Nominatim не знает", point() == "41.0263,40.5172", point())
sql(f"update baths set lat = null, lng = null, precision = null where id = {gb}")
sql(f"update bot_posts set geo_msg = 8102, geo_at = now() where visit_id = {gv}")
# 30.10: ссылка Хвоста не нашлась — Google делится и иначе: ?q=<название, адрес>, /maps/search/<запрос>, координаты в q
for link, want, what in (("https://www.google.com/maps?q=St.+George,+%D0%91%D0%B0%D0%BD%D1%81%D0%BA%D0%BE,+%D0%91%D0%BE%D0%BB%D0%B3%D0%B0%D1%80%D0%B8%D1%8F&ftid=0x14ab:0x9", "41.8361,23.4879", "?q=<название, город, страна>"),
                         ("https://www.google.com/maps/search/Asanitsa,+Bansko,+Bulgaria", "41.8296,23.4734", "/maps/search/<запрос>"),
                         ("https://maps.google.com/?q=41.026087,40.517614", "41.0261,40.5176", "координаты в ?q="),
                         ("https://www.google.com/maps/place/Paradise+Spa,+Sherbhawan+Building,+Chaksibari,+Kathmandu,+Bagmati+Province+44600,+%D0%9D%D0%B5%D0%BF%D0%B0%D0%BB/data=!4m2!3m1!1s0x39eb:0x91", "27.7155,85.3103",
                          "/maps/place/ с провинцией и зданием (Хвост, Катманду)"),
                         ("https://www.google.com/maps/place/Endemic+Mountain+Brewery,+%D1%83%D0%BB.+%D0%9C%D0%B5%D0%B4%D0%BE%D0%B2%D0%B5%D0%B5%D0%B2%D1%81%D0%BA%D0%B0%D1%8F,+17,+%D0%9C%D0%B5%D0%B4%D0%BE%D0%B2%D0%B5%D0%B5%D0%B2%D0%BA%D0%B0,+%D0%9A%D1%80%D0%B0%D1%81%D0%BD%D0%BE%D0%B4%D0%B0%D1%80%D1%81%D0%BA%D0%B8%D0%B9+%D0%BA%D1%80%D0%B0%D0%B9,+354390/data=!4m2!3m1!1s0x40f5:0x8b", "43.6646,40.0723",
                          "/maps/place/ по-русски: «ул. Медовеевская» = «Медовеевская улица» (пивоварня)")):
    sql(f"update baths set lat = null, lng = null, precision = null where id = {gb}")
    sql(f"update bot_posts set geo_msg = 8102, geo_at = now() where visit_id = {gv}")
    reply_geo(link, 86)
    check(f"ссылка Google вида {what} — точка нашлась", point() == want, point())
sql(f"update baths set lat = null, lng = null, precision = null where id = {gb}")
sql(f"update bot_posts set geo_msg = 8102, geo_at = now() where visit_id = {gv}")
# 30.10: проверка поиска на бою — текст в geo_debug, ?geodebug=<id> пишет точку и журнал шагов; второй вызов не ищет заново
did = sql("insert into geo_debug (text) values ('https://www.google.com/maps/search/Asanitsa,+Bansko,+Bulgaria') returning id").splitlines()[0]
gd = req("POST", f"/functions/v1/tg-bot?geodebug={did}", {})[1]
check("?geodebug: точка и журнал шагов (что ответил каждый геокодер и что взяли)",
      (gd.get("point") or {}).get("lat") == 41.8296 and any("взяли" in t for t in gd.get("trail") or []), gd)
check("…и в geo_debug записан результат", sql(f"select result->'point'->>'lat' from geo_debug where id = {did}") == "41.8296")
for txt, want, what in (("849VCWC8+R9", "37.42206,-122.08406", "полный Plus Code"), ("CWC8+R9 Mountain View", "37.42206,-122.08406", "короткий Plus Code с городом")):
    did = sql(f"insert into geo_debug (text) values ('{txt}') returning id").splitlines()[0]
    gd = req("POST", f"/functions/v1/tg-bot?geodebug={did}", {})[1]
    pt = gd.get("point") or {}
    check(f"{what} («{txt}») — точка формулой Google", f"{pt.get('lat', 0):.5f},{pt.get('lng', 0):.5f}" == want, gd)
sql("delete from geo_debug")
# 30.10: «поделиться» из Яндекс Карт — название, адрес по-русски, ссылка без координат; адрес находит Геокодер Яндекса
reply_geo("Elit Club SPA Merkezi\nпровинция Ризе, район Ризе Меркез, Пиричелеби, улица 2 Парк, 1\nhttps://yandex.ru/maps/org/elit_club_spa_merkezi/191362709121/", 85)
check("адрес по-русски из Яндекс Карт (Турция) — точка с Геокодера Яндекса", point() == "41.0261,40.5176", point())
sql(f"update baths set lat = null, lng = null, precision = null where id = {gb}")
sql(f"update bot_posts set geo_msg = 8102, geo_at = now() where visit_id = {gv}")
reply_geo("https://www.google.com/maps/place/Lipa+Spa,+7+Lipa+Str,+2770+Bansko,+Bulgaria/data=!4m2!3m1!1s0x14ab:0x92", 84)
check("сверка с адресом из ссылки Google: нашлась улица-тёзка в Софии, а в ссылке Банско — точку не ставим", point() == ",", point())
reply_geo("St. George, Банско, Болгария", 83)
check("«St. George, Банско, Болгария» ответом на карточку — точка найденного места", point() == "41.8361,23.4879", point())
gid = sql("select public.geo_search('St. George, Банско, Болгария')")
def geo_search_answer():
    for _ in range(30):
        r = sql(f"select status || '|' || left(content, 300) from public.geo_result({gid})")
        if r: return r
        time.sleep(0.3)
    return ""
ga = geo_search_answer()
check("поиск адреса через сервер базы (geo_search → geo_result) — функциям Supabase геокодер не отвечает", ga.startswith("200|") and "41.8361" in ga, ga)
sql(f"delete from visits where id = {gv}")
sql(f"delete from baths where id = {gb}")
sql("delete from player_accounts where tg_id = 909")

print("Точка бани: точная, но неверная — запрос Комиссии")
# 14.10: у Рублевских «точная» точка из первой выгрузки стояла в Подольске; Диман ответил координатами на карточку — бот промолчал
rb = sql("insert into baths (name, status, lat, lng, precision) values ('Тест-Рублевские', 'ok', 55.37612, 37.53521, 'exact') returning id").splitlines()[0]
rv = sql(f"insert into visits (bath_id, entered_at, duration_min, created_by, source) select {rb}, now() - interval '1 hour', 60, id, 'bot' from players where nick = 'Шурик' returning id").splitlines()[0]
sql(f"insert into visit_players (visit_id, player_id) select {rv}, id from players where nick = 'Шурик'")
sql(f"insert into bot_posts (visit_id, chat_id, source_msg, card_msg, bath_id, card_text) values ({rv}, {CHAT}, 8201, 8202, {rb}, 'Ушло в Комиссию ✅')")
sql("delete from player_accounts where tg_id = 909")
sql("insert into player_accounts (player_id, tg_id, tg_username) select id, 909, 'shurik_tg' from players where nick='Шурик'")
seen_pt = len(TELEGRAM.calls)
req("POST", "/functions/v1/tg-bot", {"update_id": 9301, "message": {"message_id": 93, "date": now(), "chat": {"id": CHAT, "type": "supergroup"},
    "from": {"id": 909, "is_bot": False, "first_name": "Шурик"}, "text": "55.783951, 37.354822",
    "reply_to_message": {"message_id": 8202, "from": {"id": 1, "is_bot": True, "username": "eblsu_bot"}, "chat": {"id": CHAT, "type": "supergroup"}, "text": "карточка"}}},
    headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET})
rpt = lambda: sql(f"select coalesce(round(lat::numeric, 4)::text, '') from baths where id = {rb}")
rq = lambda: sql(f"select coalesce(max(status), '') || ' ' || coalesce(max(source), '') || ' ' || coalesce(max(tg_msg)::text, '') from bath_point_requests where bath_id = {rb}")
for _ in range(100):   # уведомление Комиссии шлёт бот по триггеру (pg_net, до 30 с)
    if sql(f"select coalesce(max(jsonb_array_length(messages)), 0) from bath_point_requests where bath_id = {rb}") != "0": break
    time.sleep(0.3)
rid = sql(f"select coalesce(max(id), 0) from bath_point_requests where bath_id = {rb}")
calls = TELEGRAM.calls[seen_pt:]
check("точка ответом на карточку, хотя бот про неё не спрашивал — не молчим: точная не меняется, запрос Комиссии",
      rpt() == "55.3761" and rq() == "pending bot 93", (rpt(), rq()))
check("автору — 👀 на его сообщение, нового сообщения в чат нет",
      any(m == "setMessageReaction" and str(p.get("message_id")) == "93" and "👀" in json.dumps(p.get("reaction"), ensure_ascii=False) for m, p in calls)
      and not any(m == "sendMessage" and int(p.get("chat_id") or 0) == CHAT for m, p in calls))
notice = [p for m, p in calls if m == "sendMessage" and "Перенести точку бани?" in (p.get("text") or "")]
check("Комиссии в личку — обе точки, расстояние и кнопки «Перенести» / «Оставить»",
      notice and "Тест-Рублевские" in notice[0]["text"] and "47 км от нынешней" in notice[0]["text"] and f"mv:{rid}" in json.dumps(notice[0].get("reply_markup")),
      [p.get("text") for p in notice])
press(f"mv:{rid}", 909, 94)
check("не Комиссия кнопкой точку не переносит", rpt() == "55.3761" and rq().startswith("pending"))
seen_pt = len(TELEGRAM.calls)
press(f"mv:{rid}", ME, 95)
calls = TELEGRAM.calls[seen_pt:]
check("Комиссия жмёт «Перенести» — точка новая, запрос решён", rpt() == "55.7840" and rq().startswith("ok"), (rpt(), rq()))
check("уведомление Комиссии поправлено «✅ Перенесена — Леха», автору — 👍",
      any(m == "editMessageText" and "✅ Перенесена — Леха" in (p.get("text") or "") for m, p in calls)
      and any(m == "setMessageReaction" and str(p.get("message_id")) == "93" and "👍" in json.dumps(p.get("reaction"), ensure_ascii=False) for m, p in calls))
press(f"mk:{rid}", ME, 96)
check("второе нажатие уже решённое не переигрывает", rpt() == "55.7840" and rq().startswith("ok"))
sql(f"delete from visits where id = {rv}"); sql(f"delete from baths where id = {rb}"); sql("delete from player_accounts where tg_id = 909")

print("Сверка: «где была баня?» в личку тем, кто был")
# 30.10: агенты не нашли — спрашиваем участников по одной бане; ответил — следующая в ближайший заход, точка — сразу на карту
# у Шурика бывает второй Telegram из test_backend (2002) — вопрос ушёл бы туда
sql("delete from player_accounts where tg_id <> 909 and player_id = (select id from players where nick = 'Шурик')")
sql("insert into player_accounts (player_id, tg_id, tg_username) select id, 909, 'shurik_tg' from players where nick='Шурик'")
sql("update players set no_point_asks = false")
ab1 = sql("insert into baths (name, status, type, country, lat, lng, precision) values ('Тест-Сеунгвон', 'ok', 'public', 'Корея', 37.5, 127.0, 'country') returning id").splitlines()[0]
ab2 = sql("insert into baths (name, status, type, country, region, lat, lng, precision) values ('Тест-Пивоварня', 'ok', 'spa', 'Россия', 'Краснодарский край', 43.6, 39.7, 'city') returning id").splitlines()[0]
ab3 = sql("insert into baths (name, status, type, country, lat, lng, precision) values ('Тест-Осака', 'ok', 'public', 'Япония', 34.7, 135.5, 'country') returning id").splitlines()[0]
for b, k in ((ab1, 2), (ab2, 1), (ab3, 1)):
    for _ in range(k):
        v = sql(f"insert into visits (bath_id, entered_at, duration_min, status, created_by, source) select {b}, now() - interval '3 day', 60, 'ok', id, 'bot' from players where nick = 'Шурик' returning id").splitlines()[0]
        sql(f"insert into visit_players (visit_id, player_id) select {v}, id from players where nick = 'Шурик'")
sql(f"insert into legacy_visits (bath_id, year, nick, n) values ({ab2}, 2024, 'Ден', 1)")   # из таблицы — только год
for b in (ab1, ab2, ab3):
    sql(f"insert into catalog_proposals (run, bath_id, match) values ('test-asks', {b}, 20)")
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"]
day, month, year, current = sql("select to_char((now() - interval '3 day') at time zone 'Europe/Moscow', 'FMDD FMMM YYYY') "
                                "|| ' ' || to_char(now() at time zone 'Europe/Moscow', 'YYYY')").split()
ago3 = f"{day} {MONTHS[int(month) - 1]}" + (f" {year}" if year != current else "")
asks_run = lambda: req("POST", "/functions/v1/tg-bot?asks=1", {})[1].get("sent")
dms = lambda seen, who: [p for m, p in TELEGRAM.calls[seen:] if m == "sendMessage" and int(p.get("chat_id") or 0) == who]
ask_of = lambda b, nick: sql(f"select coalesce(max(id || '|' || coalesce(tg_msg, 0) || '|' || status), '') from point_asks where bath_id = {b} and player_id = (select id from players where nick = '{nick}')").split("|")
on_map = lambda b: sql(f"select precision || ' ' || (select string_agg(status || ' ' || coalesce(reject_reason, ''), ',') from catalog_proposals where bath_id = {b}) from baths where id = {b}")
check("выключено (settings.point_asks = off) — никому не пишем", asks_run() == 0)
sql("""update settings set value = '["Шурик"]' where key = 'point_asks'""")
seen = len(TELEGRAM.calls)
n1 = asks_run()
q = dms(seen, 909)
check("проба на одном: Шурику одна баня — где был чаще, с регионом, походами, датой последнего и кнопками (без «Не спрашивай»); Дену — ничего",
      n1 == 1 and len(q) == 1 and "Тест-Сеунгвон" in q[0]["text"] and f"Корея · у тебя там 2 похода, последний — {ago3}." in q[0]["text"]
      and "Пришли сюда" in q[0]["text"] and "pa:f:" in json.dumps(q[0].get("reply_markup")) and "pa:s:" not in json.dumps(q[0].get("reply_markup")) and not dms(seen, 901), (n1, [p.get("text") for p in q]))
check("пока не ответил — следующую не шлём", asks_run() == 0)
ask1 = ask_of(ab1, "Шурик")
seen = len(TELEGRAM.calls)
req("POST", "/functions/v1/tg-bot", {"update_id": 9401, "message": {"message_id": 9401, "date": now(), "chat": {"id": 909, "type": "private"},
    "from": {"id": 909, "is_bot": False, "first_name": "Шурик"}, "text": "37.566, 126.978",
    "reply_to_message": {"message_id": int(ask1[1]), "from": {"id": 1, "is_bot": True, "username": "eblsu_bot"}, "chat": {"id": 909, "type": "private"}, "text": "📍"}}},
    headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET})
calls = TELEGRAM.calls[seen:]
check("точка ответом на вопрос — сразу на карту, без Комиссии; в Сверке — «своя точка»; у вопроса пропали кнопки, Шурику 👍",
      ask_of(ab1, "Шурик")[2] == "point" and on_map(ab1) == "exact rejected own_point"
      and sql(f"select round(lat::numeric, 3) from baths where id = {ab1}") == "37.566"
      and sql(f"select count(*) from bath_point_requests where bath_id = {ab1}") == "0"
      and not any(m == "sendMessage" and "Перенести точку бани?" in (p.get("text") or "") for m, p in calls)
      and any(m == "editMessageReplyMarkup" and str(p.get("message_id")) == ask1[1] for m, p in calls)
      and any("Поставил на карту" in (p.get("text") or "") for p in dms(seen, 909)), on_map(ab1))
sql("update settings set value = '\"all\"' where key = 'point_asks'")
seen = len(TELEGRAM.calls)
asks_run()
q, q9 = dms(seen, 901), dms(seen, 909)
check("всем: Дену — его единственная баня (поход из таблицы — только сезон); одну баню — одному",
      len(q) == 1 and "Тест-Пивоварня" in q[0]["text"] and "Краснодарский край, Россия · у тебя там 1 поход, в сезоне 2024." in q[0]["text"],
      [p.get("text") for p in q])
check("…Шурик ответил — следующая баня в тот же день, не завтра", len(q9) == 1 and "Тест-Осака" in q9[0]["text"], [p.get("text") for p in q9])
ask2 = ask_of(ab2, "Ден")[0]
press(f"pa:n:{ask2}", 909, 9403)
check("чужой кнопку не нажмёт", ask_of(ab2, "Ден")[2] == "sent")
seen = len(TELEGRAM.calls)
press(f"pa:n:{ask2}", 901, 9404)
check("«🙅 Не был там» — записали, сообщение поправлено",
      ask_of(ab2, "Ден")[2] == "not_there" and any(m == "editMessageText" and "не был" in (p.get("text") or "") for m, p in TELEGRAM.calls[seen:]))
# 30.10: Леха прислал координаты отдельным сообщением, без «Ответить», — бот начал черновик похода
sql("delete from bot_sessions where tg_id = 909")
seen = len(TELEGRAM.calls)
post("34.6937, 135.5023", 9406, who=909, chat=909, chat_type="private")
check("точка в личку без «Ответить», пока ждём ответа на вопрос, — это ответ, а не новый поход",
      ask_of(ab3, "Шурик")[2] == "point" and on_map(ab3) == "exact rejected own_point"
      and any("Поставил на карту" in (p.get("text") or "") for p in dms(seen, 909)) and not sql("select state from bot_sessions where tg_id = 909"))
seen = len(TELEGRAM.calls)
asks_run()
q = dms(seen, 909)
check("следующий заход: Шурику — баня, где Ден не был (спрашиваем другого)", len(q) == 1 and "Тест-Пивоварня" in q[0]["text"], [p.get("text") for p in q])
seen = len(TELEGRAM.calls)
asks_run()
check("…молчит — больше не шлём", not dms(seen, 909))
# 01.11: молчит больше трёх часов — его баню отпускаем, ему — следующая (было — ждали три дня)
ab6 = sql("insert into baths (name, status, type, country, lat, lng, precision) values ('Тест-Шерегеш', 'ok', 'public', 'Россия', 52.9, 87.9, 'city') returning id").splitlines()[0]
v6 = sql(f"insert into visits (bath_id, entered_at, duration_min, status, created_by, source) select {ab6}, now() - interval '2 day', 60, 'ok', id, 'bot' from players where nick = 'Шурик' returning id").splitlines()[0]
sql(f"insert into visit_players (visit_id, player_id) select {v6}, id from players where nick = 'Шурик'")
sql(f"insert into catalog_proposals (run, bath_id, match) values ('test-asks', {ab6}, 20)")
sql("update point_asks set sent_at = now() - interval '4 hours' where status = 'sent' and player_id = (select id from players where nick = 'Шурик')")
seen = len(TELEGRAM.calls)
asks_run()
q = dms(seen, 909)
check("молчит больше трёх часов — его баню отпускаем, ему — следующая, а не ждём три дня",
      ask_of(ab2, "Шурик")[2] == "skipped" and len(q) == 1 and "Тест-Шерегеш" in q[0]["text"], (ask_of(ab2, "Шурик"), [p.get("text") for p in q]))
# примерная точка «по городу», но в другом конце страны (30.10: «Rize» стояла в Анталье) — ответ на вопрос всё равно принимаем
ab4 = sql("insert into baths (name, status, type, country, lat, lng, precision) values ('Тест-Кедровый дом', 'ok', 'public', 'Россия', 64.68631, 97.74531, 'city') returning id").splitlines()[0]
sql(f"insert into legacy_visits (bath_id, year, nick, n) values ({ab4}, 2026, 'Ден', 1)")
sql(f"insert into catalog_proposals (run, bath_id, match) values ('test-asks', {ab4}, 20)")
asks_run()
post("Баня Кедровый Дом\nБанковская ул., 53, село Архыз\nhttps://yandex.ru/maps/org/banya_kedrovy_dom/7743453001", 9407, who=901, chat=901, chat_type="private")
check("ответ на вопрос — без проверки расстояния до нашей примерной точки (она бывает в другом городе); «село» в адресе не мешает",
      on_map(ab4) == "exact rejected own_point" and sql(f"select round(lat::numeric, 2) from baths where id = {ab4}") == "43.56", on_map(ab4))
ab5 = sql("insert into baths (name, status, type, country, lat, lng, precision) values ('Тест-Аренда', 'ok', 'private', 'Россия', 55.7, 37.6, 'region') returning id").splitlines()[0]
sql(f"insert into legacy_visits (bath_id, year, nick, n) values ({ab5}, 2025, 'Ден', 1)")
sql(f"insert into catalog_proposals (run, bath_id, match) values ('test-asks', {ab5}, 20)")
sql(f"insert into catalog_proposals (run, bath_id, match, lat, lng) values ('test-asks-2', {ab5}, 90, 55.75, 37.62)")
seen = len(TELEGRAM.calls)
asks_run()
check("повторный прогон Сверки нашёл точку (70+) — пока её решает Комиссия, у людей не спрашиваем", not dms(seen, 901))
press(f"pa:s:{ask_of(ab2, 'Шурик')[0]}", 909, 9405)
sql(f"update catalog_proposals set status = 'new' where bath_id = {ab1}"); sql(f"update baths set precision = 'country' where id = {ab1}")
sql(f"delete from point_asks where bath_id = {ab1}")
seen = len(TELEGRAM.calls)
asks_run()
check("«🔕 Больше не спрашивай» на старом сообщении — больше не пишем", sql("select no_point_asks from players where nick = 'Шурик'") == "t" and not dms(seen, 909))
sql("update settings set value = '\"off\"' where key = 'point_asks'"); sql("update players set no_point_asks = false")
sql("delete from point_asks"); sql(f"delete from bath_point_requests where bath_id in ({ab1}, {ab2}, {ab3})")
sql(f"delete from visits where bath_id in ({ab1}, {ab2}, {ab3}, {ab6})"); sql(f"delete from legacy_visits where bath_id in ({ab2}, {ab4}, {ab5})")
sql(f"delete from baths where id in ({ab1}, {ab2}, {ab3}, {ab4}, {ab5}, {ab6})"); sql("delete from player_accounts where tg_id = 909")

print("«Где была баня?» по решённым в Сверке без точки (02.11)")
cands = lambda: sql("select coalesce(string_agg(distinct e->>'bath', ','), '') from jsonb_array_elements(point_ask_candidates()) e").split(",")
db1 = sql("insert into baths (name, status, type, country, lat, lng, precision) values ('Тест-Принятая', 'ok', 'public', 'ОАЭ', 24.4, 54.4, 'region') returning id").splitlines()[0]
db2 = sql("insert into baths (name, status, type, country, lat, lng, precision) values ('Тест-Отклонённая', 'ok', 'spa', 'Россия', 55.7, 37.6, 'region') returning id").splitlines()[0]
db3 = sql("insert into baths (name, status, type, country, lat, lng, precision) values ('Тест-Вернули', 'ok', 'public', 'Испания', 40.4, -3.7, 'city') returning id").splitlines()[0]
for b in (db1, db2, db3):
    sql(f"insert into legacy_visits (bath_id, year, nick, n) values ({b}, 2025, 'Шурик', 1)")
sql(f"insert into catalog_proposals (run, bath_id, match, status) values ('test-dec', {db1}, 70, 'accepted'), ('test-dec', {db2}, 55, 'rejected'), ('test-dec', {db3}, 60, 'accepted')")
sql(f"insert into catalog_proposals (run, bath_id, match, lat, lng) values ('test-dec2', {db3}, 70, 38.1, -1.3)")
c = cands()
check("принятая без точки и отклонённая «другая баня» — спрашиваем тех, кто был", db1 in c and db2 in c, c)
check("вернули в Сверку с точкой 70+ — ждёт Комиссию, не спрашиваем", db3 not in c, c)
sql(f"update baths set precision = 'exact' where id = {db1}")
check("точка стала точной — не спрашиваем", db1 not in cands())
sql(f"delete from legacy_visits where bath_id in ({db1}, {db2}, {db3})"); sql(f"delete from baths where id in ({db1}, {db2}, {db3})")

print("Ответы Шурика 01.11: старые вопросы о цене и переспрос «Не нашёл»")
sql("delete from player_accounts where tg_id = 909 or (tg_id <> 909 and player_id = (select id from players where nick = 'Шурик'))")
sql("insert into player_accounts (player_id, tg_id, tg_username) select id, 909, 'shurik_tg' from players where nick='Шурик'")
sql("delete from bot_sessions where tg_id = 909")
hb = sql("insert into baths (name, status, type, country) values ('Тест-Хюттельдорф', 'ok', 'public', 'Австрия') returning id").splitlines()[0]
def dm_reply(mid, text, to_text, to_mid=7001):
    req("POST", "/functions/v1/tg-bot", {"update_id": 9800 + mid, "message": {"message_id": mid, "date": now(), "chat": {"id": 909, "type": "private"},
        "from": {"id": 909, "is_bot": False, "first_name": "Шурик"}, "text": text,
        "reply_to_message": {"message_id": to_mid, "from": {"id": 1, "is_bot": True, "username": "eblsu_bot"}, "chat": {"id": 909, "type": "private"}, "text": to_text}}},
        headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET})
dm_reply(9801, "Вход 14,4€", "💰 Сколько стоил вход в «Тест-Хюттельдорф»? Напиши цифру — поставлю в карточку поста в чате.")
check("ответ «Вход 14,4€» на старый вопрос о цене (черновик закрыт) — цена записана в баню из вопроса",
      sql(f"select price || ' ' || currency from bath_prices where bath_id = {hb}") == "14.4 EUR", sql(f"select price || ' ' || currency from bath_prices where bath_id = {hb}"))
seen = len(TELEGRAM.calls)
dm_reply(9802, "450", "🍺 Сколько стоило пиво в «Тест-Хюттельдорф»? Напиши цифру — поставлю в карточку поста в чате.")
check("…за границей без знака валюты — переспрашивает валюту, рубли не пишет",
      sql(f"select count(*) from bath_beer_prices where bath_id = {hb}") == "0"
      and any("В какой валюте" in (p.get("text") or "") for m, p in TELEGRAM.calls[seen:] if m == "sendMessage"))
kb = sql("insert into baths (name, status, type, country, lat, lng, precision) values ('Тест-Корея', 'ok', 'public', 'Корея', 37.5, 127.0, 'city') returning id").splitlines()[0]
ka = sql(f"insert into point_asks (bath_id, player_id, tg_chat, tg_msg, status, sent_at) select {kb}, id, 909, 7100, 'skipped', now() - interval '4 hours' from players where nick = 'Шурик' returning id").splitlines()[0]
dm_reply(9803, "55.7558, 37.6173", "Не нашёл, где это. Пришли ссылку, где на карте видна точка, адрес с городом и улицей или геопозицию (📎 → Геопозиция).", to_mid=7101)
check("ответ на переспрос «Не нашёл…» — это ответ на последний вопрос «где была баня?» (ссылка Шурика терялась)",
      sql(f"select status from point_asks where id = {ka}") == "point" and sql(f"select precision from baths where id = {kb}") == "exact")
sql(f"delete from point_asks where id = {ka}"); sql(f"delete from baths where id in ({hb}, {kb})"); sql("delete from player_accounts where tg_id = 909")

print("Рейтинг бани — «оцени баню» после «засчитано»")
# 01.11: приглашение со ссылкой на страницу оценки, напоминания через 3 и 12 часов, оценил — тишина
sql("delete from player_accounts where tg_id = 909 or (tg_id <> 909 and player_id = (select id from players where nick = 'Шурик'))")
sql("insert into player_accounts (player_id, tg_id, tg_username) select id, 909, 'shurik_tg' from players where nick='Шурик'")
sql("delete from rating_asks")
rtb = sql("insert into baths (name, status, type) values ('Тест-Оценка', 'ok', 'public') returning id").splitlines()[0]
rtv = sql(f"insert into visits (bath_id, entered_at, duration_min, status, created_by, source) select {rtb}, '2026-11-01T18:00:00+03', 120, 'pending', id, 'bot' from players where nick = 'Шурик' returning id").splitlines()[0]
sql(f"insert into visit_players (visit_id, player_id) select {rtv}, id from players where nick in ('Шурик', 'Леха')")
sql(f"update visits set status = 'ok' where id = {rtv}")
rate_run = lambda: req("POST", "/functions/v1/tg-bot?rateasks=1", {})[1].get("sent")
rdm = lambda seen, who: [p for m, p in TELEGRAM.calls[seen:] if m == "sendMessage" and int(p.get("chat_id") or 0) == who]
seen = len(TELEGRAM.calls)
n = rate_run()
q9, q0 = rdm(seen, 909), rdm(seen, ME)
check("«засчитано» — обоим из компании «оцени баню» с кнопкой — личная ссылка с ключом на лёгкую страницу оценки",
      n == 2 and len(q9) == 1 and len(q0) == 1 and "Тест-Оценка" in q9[0]["text"] and "rate.html?t=" + sql(f"select token from rating_asks where visit_id = {rtv} and player_id = (select id from players where nick = 'Шурик')") in json.dumps(q9[0].get("reply_markup"))
      and "web_app" not in json.dumps(q9[0].get("reply_markup")), (n, q9))
check("…повторный запуск сразу — ничего (напоминание через три часа)", rate_run() == 0)
sql(f"update rating_asks set next_at = now() - interval '1 minute' where visit_id = {rtv}")
sql(f"insert into bath_ratings (visit_id, bath_id, player_id, stove, steam, aqua, outdoor, kitchen, atmosphere, service, prices) select {rtv}, {rtb}, id, 4, 4, 4, 4, 4, 4, 4, 4 from players where nick = 'Шурик'")
seen = len(TELEGRAM.calls)
rate_run()
check("через три часа — напоминание тому, кто не оценил; оценившему — тишина",
      not rdm(seen, 909) and len(rdm(seen, ME)) == 1 and "Напоминаю" in rdm(seen, ME)[0]["text"])
for _ in range(3):
    sql(f"update rating_asks set next_at = now() - interval '1 minute' where visit_id = {rtv}"); rate_run()
check("всего три сообщения — приглашение и два напоминания, дальше не пишем",
      sql(f"select stage from rating_asks where visit_id = {rtv} and player_id = (select id from players where nick = 'Леха')") == "3")
# 03.11: Леху по ошибке отметили в походе, потом заменили — его просьба оценить снимается вместе с ним
sql(f"delete from visit_players where visit_id = {rtv} and player_id = (select id from players where nick = 'Леха')")
check("убрали человека из похода — его просьбы оценить больше нет (бот не напомнит)",
      sql(f"select count(*) from rating_asks where visit_id = {rtv} and player_id = (select id from players where nick = 'Леха')") == "0"
      and sql(f"select count(*) from rating_asks where visit_id = {rtv} and player_id = (select id from players where nick = 'Шурик')") == "1")
# 08.11: поход ещё на проверке — бот зовёт оценить сразу, с пометкой, что в рейтинг попадёт после «засчитано»
rpv = sql(f"insert into visits (bath_id, entered_at, duration_min, status, created_by, source) select {rtb}, now(), 120, 'pending', id, 'bot' from players where nick = 'Леха' returning id").splitlines()[0]
sql(f"insert into visit_players (visit_id, player_id) select {rpv}, id from players where nick = 'Леха'")
seen = len(TELEGRAM.calls); rate_run(); qp = rdm(seen, ME)
check("поход на проверке — «оцени баню» сразу, «в рейтинг — когда Комиссия засчитает»",
      len(qp) == 1 and "засчитает" in qp[0]["text"], qp)
sql(f"update visits set status = 'rejected' where id = {rpv}")
check("…отклонили поход — просьба оценить снята", sql(f"select count(*) from rating_asks where visit_id = {rpv}") == "0")
# 09.11 (Ден): баню уже оценивал — одно сообщение «обнови, если что-то поменялось», без напоминаний
rav = sql(f"insert into visits (bath_id, entered_at, duration_min, status, created_by, source) select {rtb}, now(), 120, 'pending', id, 'bot' from players where nick = 'Шурик' returning id").splitlines()[0]
sql(f"insert into visit_players (visit_id, player_id) select {rav}, id from players where nick = 'Шурик'")
seen = len(TELEGRAM.calls); rate_run(); qa = rdm(seen, 909)
check("уже оценённая баня — одно сообщение «ты уже оценивал… напоминать не буду», с кнопкой оценки",
      len(qa) == 1 and "уже оценивал" in qa[0]["text"] and "rate.html?t=" in json.dumps(qa[0].get("reply_markup"))
      and sql(f"select stage from rating_asks where visit_id = {rav}") == "3", qa)
sql(f"update rating_asks set next_at = now() - interval '1 minute' where visit_id = {rav}")
seen = len(TELEGRAM.calls); rate_run()
check("…напоминаний по ней нет", not rdm(seen, 909))
sql(f"delete from visits where id in ({rtv}, {rpv}, {rav})"); sql(f"delete from baths where id = {rtb}"); sql("delete from player_accounts where tg_id = 909")

print("Действия бота по просьбе владельца (bot_actions)")
from local import TELEGRAM
seen = len(TELEGRAM.calls)
aid = sql(f"insert into bot_actions (kind, chat_id, message_id, emoji) values ('react', {CHAT}, 4242, '👍') returning id").splitlines()[0]
check("запись в bot_actions — бот ставит реакцию на сообщение (замена 🤔 на 👍)",
      wait(f"select coalesce(result, '') from bot_actions where id = {aid}", "ok")
      and any(m == "setMessageReaction" and int(p.get("message_id") or 0) == 4242 and (p.get("reaction") or [{}])[0].get("emoji") == "👍" for m, p in TELEGRAM.calls[seen:]))
seen = len(TELEGRAM.calls)
pid = sql(f"""insert into bot_actions (kind, chat_id, payload) values ('poll', {CHAT},
  '{{"question": "Как назвать?", "options": ["Раз", "Два", "Три"], "multiple": true}}') returning id""").splitlines()[0]
polls = lambda: [p for m, p in TELEGRAM.calls[seen:] if m == "sendPoll"]
check("запись в bot_actions — бот присылает опрос в чат: несколько ответов, номер сообщения записан",
      wait(f"select coalesce(result, '') from bot_actions where id = {pid}", "ok") and len(polls()) == 1
      and polls()[0].get("question") == "Как назвать?" and [o.get("text") for o in polls()[0].get("options") or []] == ["Раз", "Два", "Три"]
      and polls()[0].get("allows_multiple_answers") is True and sql(f"select message_id is not null from bot_actions where id = {pid}") == "t", polls())
req("POST", "/functions/v1/tg-bot?actions=1", {})
check("повторный вызов не присылает опрос второй раз", len(polls()) == 1)
buttons = lambda: [p for m, p in TELEGRAM.calls[seen:] if m == "sendMessage" and "reply_markup" in p]
seen = len(TELEGRAM.calls)
bid = sql(f"""insert into bot_actions (kind, chat_id, payload) values ('button', {CHAT}, '{{"label": "Я в бане"}}') returning id""").splitlines()[0]
check("запись в bot_actions — бот присылает сообщение с кнопкой мини-приложения (для закрепа в группе)",
      wait(f"select coalesce(result, '') from bot_actions where id = {bid}", "ok") and len(buttons()) == 1
      and buttons()[0]["reply_markup"]["inline_keyboard"][0][0] == {"text": "Я в бане", "url": "https://t.me/eblsu_bot?startapp=visit"}
      and sql(f"select message_id is not null from bot_actions where id = {bid}") == "t", buttons())
check("гость в bot_actions не пишет", req("POST", "/rest/v1/bot_actions", {"kind": "react", "chat_id": 1, "message_id": 1})[0] in (401, 403))

from local import _status
clip = b"\x00\x00\x00\x18ftypmp42" + bytes(range(256))
clip_url = API + "/storage/v1/object/bot-videos/test.mp4"
service = _status["SERVICE_ROLE_KEY"]
upload = urllib.request.Request(clip_url, data=clip, headers={"apikey": service, "Authorization": "Bearer " + service,
                                "Content-Type": "video/mp4", "x-upsert": "true"})
with urllib.request.urlopen(upload) as response:
    check("видео загружено в закрытый бакет", response.status in (200, 201))
check("гость не может скачать видео", req("GET", "/storage/v1/object/public/bot-videos/test.mp4")[0] in (400, 403, 404))
seen = len(TELEGRAM.calls)
def video_action(chat, file):
    return sql(f"""insert into bot_actions (kind, chat_id, payload) values ('video', {chat},
      '{{"file": "{file}", "caption": "🏆 Чемпионы!"}}') returning id""").splitlines()[0]

for target, file, reason in [(CHAT, "test.mp4", "не чат лиги"), (league, "../test.mp4", "проверь файл и подпись"),
                             (league, "missing.mp4", "нет видео в хранилище")]:
    action = video_action(target, file)
    check(f"видео не уходит — {reason}", wait(f"select result from bot_actions where id = {action}", reason))
action = video_action(league, "test.mp4")
check("бот сохранил номер поста с видео", wait(f"select result from bot_actions where id = {action} and message_id is not null", "ok"))
req("POST", "/functions/v1/tg-bot?actions=1", {})
videos = [p for m, p in TELEGRAM.calls[seen:] if m == "sendVideo"]
check("ровно одно видео с подписью в чат лиги", len(videos) == 1 and videos[0]["chat_id"] == str(league)
      and videos[0]["video"] == clip and videos[0]["caption"] == "🏆 Чемпионы!" and videos[0]["supports_streaming"] == "true")

seen = len(TELEGRAM.calls)
rid = sql(f"""insert into bot_actions (kind, chat_id, payload)
              select 'reply_to_visit', {league}, jsonb_build_object('player_id', id, 'text', 'Проверка ответа')
              from players where nick = 'Леха' returning id""").splitlines()[0]
replies = lambda: [p for m, p in TELEGRAM.calls[seen:] if m == "sendMessage" and p.get("text") == "Проверка ответа"]
req("POST", "/functions/v1/tg-bot?actions=1", {})

def submit_reply_visit(mid, who=ME, chat=league, chat_type="supergroup"):
    prefix = "" if chat_type == "private" else "@eblsu_bot "
    draft = post(f"{prefix}Василевские 2ч один", mid, who=who, chat=chat, chat_type=chat_type)
    if draft.get("dup"):
        card("do", who=who, chat=chat, chat_type=chat_type, cid=f"reply-other-{mid}")
    card("send", who=who, chat=chat, chat_type=chat_type, cid=f"reply-{mid}")
    return sql(f"select status from visits join bot_posts on visit_id = visits.id where chat_id = {chat} and source_msg = {mid}")

other_visits = [submit_reply_visit(1780, who=901), submit_reply_visit(1782, chat=league - 1)]
check("бот отвечает только на походы нужного автора в заданном чате",
      other_visits == ["pending"] * 2 and not replies() and sql(f"select done_at is null from bot_actions where id = {rid}") == "t",
      (other_visits, replies()))
status = submit_reply_visit(1783)
check("бот отвечает на исходный пост, а поход ждёт Комиссию",
      status == "pending" and len(replies()) == 1 and replies()[0]["chat_id"] == league
      and replies()[0]["reply_parameters"] == {"message_id": 1783, "allow_sending_without_reply": False}
      and sql(f"select result from bot_actions where id = {rid}") == "ok", (status, replies()))
status = submit_reply_visit(1784)
card("send", chat=league, cid="reply-1784-again")
check("бот отвечает на следующий поход и пропускает повторное нажатие",
      status == "pending" and len(replies()) == 2 and replies()[1]["reply_parameters"]["message_id"] == 1784,
      (status, replies()))
status = submit_reply_visit(1781, chat=ME, chat_type="private")
private_visit, copy_id = sql(f"select visit_id || '|' || league_msg from bot_posts where chat_id = {ME} and source_msg = 1781").split("|")
req("POST", f"/functions/v1/tg-bot?refresh={private_visit}", {})
check("из лички ответ идёт под копией в общем чате, обновление его не повторяет",
      status == "pending" and len(replies()) == 3 and replies()[2]["chat_id"] == league
      and replies()[2]["reply_parameters"]["message_id"] == int(copy_id), (status, replies()))

# Убираем гонку с триггером: в сценарии сами вызываем тот же обработчик новых походов.
reply_furl = sql("select value::text from settings where key = 'functions_url'")
sql("update settings set value = 'null'::jsonb where key = 'functions_url'")
try:
    site_reply = sql("insert into visits (bath_id, entered_at, duration_min, created_by) "
                     "select 5, now(), 90, id from players where nick = 'Леха' returning id").splitlines()[0]
    site_reply_by = sql("insert into visits (bath_id, entered_at, duration_min, created_by, entered_by) "
                        "select 5, now(), 90, id, (select id from players where nick = 'Витёк') "
                        "from players where nick = 'Леха' returning id").splitlines()[0]
finally:
    sql(f"update settings set value = '{reply_furl}'::jsonb where key = 'functions_url'")
req("POST", f"/functions/v1/tg-bot?new={site_reply}", {})
req("POST", f"/functions/v1/tg-bot?new={site_reply}", {})
site_card = sql(f"select card_msg from bot_posts where visit_id = {site_reply}")
check("с сайта ответ идёт под карточкой в общем чате и приходит один раз",
      site_card and len(replies()) == 4 and replies()[3]["chat_id"] == league
      and replies()[3]["reply_parameters"]["message_id"] == int(site_card), replies())
req("POST", f"/functions/v1/tg-bot?new={site_reply_by}", {})
check("когда поход за участника внесла Комиссия, ответ ему не отправляется",
      bool(sql(f"select card_msg from bot_posts where visit_id = {site_reply_by}")) and len(replies()) == 4, replies())
sql(f"delete from visits where id in ({site_reply}, {site_reply_by})")

sql(f"update bot_actions set done_at = now() where id = {rid}")
status = submit_reply_visit(1785)
check("после отключения новые походы идут без этого ответа", status == "pending" and len(replies()) == 4, (status, replies()))
sql("delete from visits where id in (select visit_id from bot_posts where source_msg between 1780 and 1785)")
sql("delete from bot_actions")

print("Вход на сайт кодом из бота")
NEWBIE = 950
sql(f"delete from player_accounts where tg_id = {NEWBIE}")
IPHONE = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"}
login_code = lambda: req("POST", "/functions/v1/tg-login?code=new", {}, headers=IPHONE)[1]


def press_dm(data, who, mid):
    """Кнопка под сообщением бота в личке."""
    update = {"update_id": 5000 + mid, "callback_query": {"id": str(mid), "from": {"id": who, "is_bot": False, "first_name": "Новичок", "username": "novichok_tg"},
              "data": data, "message": {"message_id": mid, "chat": {"id": who, "type": "private"}, "text": "🔑 Войти на сайт?"}}}
    s, _ = req("POST", "/functions/v1/tg-bot", update, headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET})
    assert s == 200, s


def dm_sent(seen):
    return [p for m, p in TELEGRAM.calls[seen:] if m == "sendMessage"]


c = login_code()
seen = len(TELEGRAM.calls)
post(f"/start login_{c['code']}", 1201, who=NEWBIE, chat=NEWBIE, chat_type="private")
ask = dm_sent(seen)
check("ссылка с сайта (/start login_…) — даже тому, кого лига не знает: «Войти на сайт?», код, откуда входят и кнопки",
      len(ask) == 1 and "Войти на сайт" in ask[0]["text"] and f"{c['code'][:3]}-{c['code'][3:]}" in ask[0]["text"]
      and "Safari, iPhone" in ask[0]["text"] and f"lg:{c['code']}" in json.dumps(ask[0].get("reply_markup")), [p.get("text") for p in ask])
seen = len(TELEGRAM.calls)
press_dm(f"lg:{c['code']}", NEWBIE, 1202)
check("«✅ Да, это я» — в коде записано, кто подтвердил, сообщение — «вернись на сайт»",
      sql(f"select tg_id from login_codes where code = '{c['code']}' and confirmed_at is not null") == str(NEWBIE)
      and any(m == "editMessageText" and "вернись на сайт" in (p.get("text") or "") for m, p in TELEGRAM.calls[seen:]))
s, r = req("POST", "/functions/v1/tg-login?code=poll", {"code": c["code"], "secret": c["secret"]})
check("…и сайт своим секретом входит: новичку дальше — выбрать ник", s == 200 and r.get("token_hash") and r.get("nick") is None, (s, r))
press_dm(f"lx:{c['code']}", NEWBIE, 1203)
check("кнопка на старом сообщении уже ничего не меняет", sql(f"select denied_at is null from login_codes where code = '{c['code']}'") == "t")
c = login_code()
seen = len(TELEGRAM.calls)
post(f"{c['code'][:3].lower()} {c['code'][3:].lower()}", 1204, chat=ME, chat_type="private")
ask = dm_sent(seen)
press_dm(f"lx:{c['code']}", ME, 1205)
check("код текстом в личку (любой регистр, с пробелом) — тот же вопрос; «✖️ Нет» — сайт перестанет ждать",
      len(ask) == 1 and "Войти на сайт" in ask[0]["text"] and sql(f"select denied_at is not null from login_codes where code = '{c['code']}'") == "t",
      [p.get("text") for p in ask])
seen = len(TELEGRAM.calls)
post("/start login_ZZZZZZ", 1206, who=NEWBIE, chat=NEWBIE, chat_type="private")
check("ссылка с устаревшим кодом — бот так и говорит", any("Код устарел" in (p.get("text") or "") for p in dm_sent(seen)))
sql("delete from bot_sessions")
seen = len(TELEGRAM.calls)
st = post("Banya1", 1207, chat=ME, chat_type="private")
check("шесть латинских букв, но не код — обычный пост про баню", st is not None and not any("Войти" in (p.get("text") or "") for p in dm_sent(seen)), st)
sql("delete from bot_sessions"); sql(f"delete from player_accounts where tg_id = {NEWBIE}")

print("Кубок: бот объявляет итоги туров; долгая на время кубка — после подтверждения")
rounds0 = sql("select json_agg(r) from cup_rounds r")
sql("delete from cup_posts"); sql("delete from cup_transitions"); sql("delete from cup_teams")
cup_call = lambda mode: (req("GET", f"/functions/v1/week-results?cup={mode}")[1] or {}).get("cup")
cup_said = lambda seen: [p.get("text") or "" for m, p in TELEGRAM.calls[seen:] if m == "sendMessage" and int(p.get("chat_id") or 0) == league]
sql("update cup_rounds set starts_at = now() - interval '1 hour', ends_at = now() + interval '2 days' where n = 1")
sql("update cup_rounds set starts_at = now() + interval '2 days', ends_at = now() + interval '9 days' where n = 2")
CUP = (("Ден", "Арс", "Alex B"), ("Витёк", "Женёк В", "Миша П"))
for num, team in enumerate(CUP, 1):
    t = sql(f"insert into cup_teams (round, num) values (1, {num}) returning id").splitlines()[0]
    for n in team: sql(f"insert into cup_team_players (team_id, player_id) select {t}, id from players where nick = '{n}'")
seen = len(TELEGRAM.calls)
r = cup_call("post")
check("первый тур идёт, итогов ещё нет — бот молчит (старт объявлен 22.11, второй раз не объявляется)",
      cup_said(seen) == [] and cup_call("dry") == [] and sql("select count(*) from cup_posts") == "0", (r, cup_said(seen)))
# строка «Засчитано» в карточке похода (23.11): участнику кубка в его тур — очки и чемпионата, и кубка
kb = sql("insert into baths (name, country, region, type, status) values ('Тест-Кубок-Карточка', 'Россия', 'Москва', 'spa', 'ok') returning id").splitlines()[0]
kv = sql(f"insert into visits (bath_id, entered_at, posted_at, duration_min, created_by, source, status, moderated_by, moderated_at) select {kb}, now() - interval '30 minutes', "
         f"now() - interval '30 minutes', 60, id, 'bot', 'ok', (select id from players where nick = 'Витёк'), now() from players where nick = 'Ден' returning id").splitlines()[0]
sql(f"insert into visit_players (visit_id, player_id) select {kv}, id from players where nick in ('Ден', 'Фил')")
sql(f"insert into bot_posts (visit_id, chat_id, source_msg, card_msg, bath_id, card_text, verdict_text) values ({kv}, {CHAT}, 7201, 7202, {kb}, "
    f"E'Ушло в Комиссию ✅ <b>Ден</b>\\n\\nсводка: 🏷 Хуитнес', 'старая строка')")
req("POST", "/functions/v1/recompute", {})
kline = lambda: sql(f"select verdict_text from bot_posts where visit_id = {kv}")
sql(f"update baths set name = 'Тест-Кубок-Карточка-2' where id = {kb}")   # правка бани → карточка и строка решения обновляются
for _ in range(90):
    if kline() != "старая строка": break
    time.sleep(0.5)
check("«Засчитано» у участника кубка: чемпионат — всем в походе, кубок — баня не в зачёте (хуитнес)",
      "Чемпионат: " in kline() and "Ден +" in kline() and "Фил +" in kline() and "Кубок: баня не в зачёте кубка — 0" in kline(), kline())
old = kline()
sql(f"update baths set type = 'public' where id = {kb}")
for _ in range(90):
    if kline() != old: break
    time.sleep(0.5)
kcup = kline().split("Кубок: ")[-1]
check("…общественная баня — в строке кубка очки только того, кто играет в туре", "Чемпионат: " in kline() and "Ден +" in kcup and "Фил" not in kcup, kline())
sql(f"delete from visits where id = {kv}"); sql(f"delete from baths where id = {kb}")
pl = lambda nick, total, to: {"nick": nick, "total": total, "baths": 1, "place": 1, "to": to}
prop = {"round": 1, "draw": True, "rest": [], "basis": "тест",
        "results": [{"num": 1, "path": "champions", "place": 1, "total": 12, "baths": 3, "places": 9, "players": [pl("Ден", 6, "champions"), pl("Арс", 4, "champions"), pl("Alex B", 2, "champions")]},
                    {"num": 2, "path": "champions", "place": 2, "total": 7, "baths": 3, "places": 12, "lot": True, "players": [pl("Витёк", 4, "losers"), pl("Женёк В", 3, "losers"), pl("Миша П", 0, "out")]}],
        "teams": [{"num": 1, "path": "champions", "players": ["Ден", "Арс", "Alex B"]}, {"num": 2, "path": "losers", "players": ["Витёк", "Женёк В", "Шурик"]}]}
put = lambda rnd, p: sql(f"""insert into cup_transitions (round, proposal, basis, proposed_at, accepted_at) values ({rnd}, '{json.dumps(p, ensure_ascii=False)}', 'тест', now(), now())
                             on conflict (round) do update set proposal = excluded.proposal, accepted_at = now()""")
put(1, prop)
seen = len(TELEGRAM.calls)
cup_call("post")
said = cup_said(seen)
check("Комиссия приняла итоги тура — одно сообщение: очки команд, составы следующего тура со жребием, кто покидает кубок",
      len(said) == 1 and "итоги тура 1" in said[0] and "Ден 6 · Арс 4 · Alex B 2 — <b>12</b>" in said[0] and "Тур 2" in said[0]
      and "Путь ебланов</i> — слепой жребий, пар больше не выбирают:" in said[0] and "Поприветствуем наших ебланов: Витёк, Женёк В\n<i>Путь ебланов" in said[0]
      and "Ебланы, не грустите" in said[0] and "• Витёк, Женёк В, Шурик" in said[0] and "Покидают кубок: Миша П" in said[0] and "уточнение" not in said[0]
      and "<b>7</b> · место по жребию" in said[0] and "<b>12</b> · место" not in said[0], said)
seen = len(TELEGRAM.calls)
cup_call("post")
check("…и только один раз", cup_said(seen) == [])
prop["teams"][1]["players"] = ["Витёк", "Женёк В", "Фил"]
put(1, prop)
seen = len(TELEGRAM.calls)
cup_call("post")
said = cup_said(seen)
check("итоги отменили и приняли заново — выходит уточнение с новым составом", len(said) == 1 and "уточнение" in said[0] and "• Витёк, Женёк В, Фил" in said[0], said)
fin = {"round": 5, "draw": False, "rest": [], "basis": "тест", "teams": [],
       "results": [{"num": 1, "path": "champions", "place": 1, "total": 9, "baths": 3, "places": 9, "players": [pl(n, 3, "winner") for n in CUP[0]]},
                   {"num": 2, "path": "losers", "place": 1, "total": 6, "baths": 3, "places": 12, "players": [pl(n, 2, "second") for n in CUP[1]]}]}
put(5, fin)
seen = len(TELEGRAM.calls)
cup_call("post")
said = cup_said(seen)
check("финал: кто выиграл кубок и кто второй, следующего тура нет",
      len(said) == 1 and "Кубок выиграли Ден, Арс и Alex B!" in said[0] and "🥈 Витёк, Женёк В и Миша П — второе место. Пройти путь ебланов" in said[0] and "Тур 6" not in said[0], said)
# шутки в чате (28.11): строка на каждую команду по регламентному туру 2 — кто дальше, кто к ебланам, кто вместо кого, полные ебланы
n18 = sql("select nick from players order by nick limit 18").splitlines()
A, B, C, D, E, F, G, H, I, K, L, M, N, O, P, R, S, T = n18
p2 = {"round": 2, "draw": False, "rest": [], "basis": "тест",
      "results": [{"num": 1, "path": "champions", "place": 1, "total": 9, "players": [pl(A, 3, "champions"), pl(B, 3, "champions"), pl(C, 3, "champions")]},
                  {"num": 2, "path": "champions", "place": 2, "total": 6, "players": [pl(D, 3, "champions"), pl(E, 2, "champions"), pl(F, 1, "losers")]},
                  {"num": 3, "path": "champions", "place": 3, "total": 3, "players": [pl(G, 3, "champions"), pl(H, 0, "losers"), pl(I, 0, "losers")]},
                  {"num": 4, "path": "losers", "place": 1, "total": 9, "players": [pl(K, 3, "losers"), pl(L, 3, "losers"), pl(M, 3, "losers")]},
                  {"num": 5, "path": "losers", "place": 2, "total": 6, "players": [pl(N, 3, "losers"), pl(O, 2, "losers"), pl(P, 1, "out")]},
                  {"num": 6, "path": "losers", "place": 3, "total": 3, "players": [pl(R, 3, "losers"), pl(S, 0, "out"), pl(T, 0, "out")]}],
      "teams": [{"num": 1, "path": "champions", "players": [A, B, C]}, {"num": 2, "path": "champions", "players": [D, E, G]},
                {"num": 3, "path": "losers", "players": [K, L, M]}, {"num": 4, "path": "losers", "players": [N, O, R]}, {"num": 5, "path": "losers", "players": [H, I, F]}]}
put(2, p2)
seen = len(TELEGRAM.calls)
cup_call("post")
said = cup_said(seen)
check("итоги тура 2 в чате — шутки по командам: целиком, «не ссать», новая команда ебланов, полные ебланы; Комиссии — без шуток",
      len(said) == 1 and f"🥇 Команда 1: {A}, {B} и {C} — снова целиком" in said[0]
      and f"Команда 2: {D} и {E} идут дальше, а {F} — к ебланам. Парни, не ссать: вместо еблана к вам переходит нормальный участник — {G} из 3-й команды." in said[0]
      and f"Команда 3: {G} ушёл наверх, а {H} и {I} вместе с {F} из 2-й — новая команда пути ебланов" in said[0]
      and f"Команда 2: {N} и {O} остаются, {P} покидает кубок как полный еблан. Вместо него — {R} из 3-й" in said[0]
      and f"Команда 3: {S} и {T} — полные ебланы, покидают кубок" in said[0] and "Покидают кубок:" not in said[0]
      and "Ебланы, не грустите" not in said[0], said)
# итоги тура — Комиссии в личку (24.11): предложение с кнопками, «Другой жребий» и «Принять» под сообщением
sql("delete from cup_posts"); sql("delete from cup_transitions"); sql("delete from cup_teams"); sql("delete from cup_asks")
sql("update cup_rounds set starts_at = now() - interval '8 days', ends_at = now() - interval '1 hour' where n = 1")
sql("update cup_rounds set starts_at = now() - interval '1 hour', ends_at = now() + interval '7 days' where n = 2")
nicks18 = sql("select nick from players order by (nick = 'Леха') desc, nick limit 18").splitlines()
for num in range(6):
    t = sql(f"insert into cup_teams (round, num) values (1, {num + 1}) returning id").splitlines()[0]
    for nk in nicks18[num * 3:num * 3 + 3]: sql(f"insert into cup_team_players (team_id, player_id) select {t}, id from players where nick = '{nk}'")
ask_call = lambda mode="post": (req("GET", f"/functions/v1/week-results?cupask={mode}")[1] or {}).get("asks")
to_me = lambda seen, method: [p for m, p in TELEGRAM.calls[seen:] if m == method and int(p.get("chat_id") or 0) == ME]
kb_data = lambda p: [b["callback_data"] for row in (p.get("reply_markup") or {}).get("inline_keyboard", []) for b in row]
seen = len(TELEGRAM.calls)
r = ask_call()
asked = to_me(seen, "sendMessage")
check("тур сыгран — Комиссии в личку предложение итогов: места, составы тура 2 со жребием пути ебланов, кнопки «Принять» и «Другой жребий»",
      len(asked) == 1 and "тур 1 сыгран" in asked[0]["text"] and "Путь ебланов</i> — по жребию" in asked[0]["text"] and "Тур 2" in asked[0]["text"]
      and kb_data(asked[0]) == ["cupy:1", "cupr:1"] and cup_said(seen) == [] and sql("select count(*) from cup_teams where round = 2") == "0", (r, asked))
seen = len(TELEGRAM.calls)
r = ask_call()
check("…второй раз не пишет и ничего не правит, пока очки те же", to_me(seen, "sendMessage") == [] and to_me(seen, "editMessageText") == [], (r, TELEGRAM.calls[seen:]))
seen = len(TELEGRAM.calls)
press_dm("cupy:1", 901, 7301)
check("кнопку нажал не участник Комиссии — итоги не приняты", sql("select count(*) from cup_teams where round = 2") == "0" and sql("select count(*) from cup_transitions where accepted_at is not null") == "0")
was = sql("select proposal->'teams' from cup_transitions where round = 1")
for i in range(6):   # жребий может и совпасть — тянем, пока не выйдет другой
    seen = len(TELEGRAM.calls)
    press_dm("cupr:1", ME, 7302 + i)
    if sql("select proposal->'teams' from cup_transitions where round = 1") != was: break
ed = to_me(seen, "editMessageText")
check("«Другой жребий» — в том же сообщении новые составы пути ебланов, кнопки на месте",
      sql("select proposal->'teams' from cup_transitions where round = 1") != was and len(ed) == 1 and "Жребий перетянул Леха" in ed[0]["text"] and kb_data(ed[0]) == ["cupy:1", "cupr:1"], ed)
seen = len(TELEGRAM.calls)
press_dm("cupy:1", ME, 7310)
ed = to_me(seen, "editMessageText")
said = []
for _ in range(40):
    said = cup_said(seen)
    if said: break
    time.sleep(0.5)
check("«Принять» — команды тура 2 заведены, принял Леха, кнопки сняты, итоги ушли в чат лиги",
      sql("select count(*) from cup_teams where round = 2") == "6" and sql("select p.nick from cup_transitions t join players p on p.id = t.accepted_by where t.round = 1") == "Леха"
      and len(ed) == 1 and "Принято — Леха" in ed[0]["text"] and kb_data(ed[0]) == [] and sql("select count(*) from cup_asks") == "0"
      and len(said) == 1 and "итоги тура 1" in said[0], (ed, said))
seen = len(TELEGRAM.calls)
r = ask_call()
check("итоги приняты, тур 2 идёт — Комиссию больше не спрашиваем", to_me(seen, "sendMessage") == [] and r == [], r)
sql("delete from cup_posts"); sql("delete from cup_transitions"); sql("delete from cup_teams"); sql("delete from cup_asks")
sql(f"update cup_rounds r set starts_at = x.starts_at, ends_at = x.ends_at from json_populate_recordset(null::cup_rounds, '{rounds0}') x where x.n = r.n")
# долгая на время кубка: бот «+1» не обещает
vid = visit_ago(4)
seen = len(TELEGRAM.calls)
post("долгая", 1301, chat=ME, chat_type="private")
plain = " ".join(p.get("text") or "" for p in dm_sent(seen))
sql(f"delete from visits where id = {vid}")
sql("""insert into settings (key, value) values ('long_confirm', jsonb_build_object('from', now() - interval '1 day', 'to', now() + interval '1 day'))
       on conflict (key) do update set value = excluded.value""")
vid = visit_ago(4)
seen = len(TELEGRAM.calls)
post("долгая", 1302, chat=ME, chat_type="private")
gated = " ".join(p.get("text") or "" for p in dm_sent(seen))
check("долгая вне кубка — «+1 всей компании»; на время кубка — «после подтверждения» и что ответить на сообщение о походе",
      "+1 всей компании" in plain and "после подтверждения" in gated and "ответь на сообщение о походе" in gated and "+1 всей компании" not in gated, (plain, gated))
sql(f"delete from visits where id = {vid}")
# 24.11: долгую выбрали ещё в черновике — про подтверждение карточка молчала; из лички отвечать надо на копию в чате лиги
def dm_visit(text, mid):
    sql("delete from bot_sessions")
    seen = len(TELEGRAM.calls)
    post(text, mid, chat=ME, chat_type="private"); post("один", mid + 1, chat=ME, chat_type="private")
    draft = " ".join(p.get("text") or "" for m, p in TELEGRAM.calls[seen:])
    seen = len(TELEGRAM.calls)
    post("да", mid + 2, chat=ME, chat_type="private")
    v = sql("select max(v.id) from visits v join players p on p.id = v.created_by where p.nick = 'Леха' and v.source = 'bot'")
    out = [(int(p.get("chat_id") or 0), p.get("text") or "") for m, p in TELEGRAM.calls[seen:] if m in ("sendMessage", "editMessageText")]
    return v, draft, " ".join(t for c, t in out if c == ME), " ".join(t for c, t in out if c == league)
vid, draft, mine_txt, copy_txt = dm_visit("Василевские 3ч", 1310)
check("кубок, долгая из черновика в личке: в черновике — «после подтверждения», в карточке — ответить на неё или на копию в чате лиги, в копии — та же просьба",
      "в зачёт после подтверждения" in draft and "на её копию в чате лиги" in mine_txt and "кто-то из похода" in copy_txt
      and "на её копию в чате лиги" not in copy_txt, (draft, mine_txt, copy_txt))
# 24.11: Комиссия подтвердила долгую — в карточке и её копии в чате лиги очки пересчитаны (+1 за долгую), пометка «подтверждена»
sql(f"update visits set status = 'ok', moderated_by = (select id from players where nick = 'Витёк') where id = {vid}")
wait(f"select left(coalesce(verdict_text, ''), 11) from bot_posts where visit_id = {vid}", "👍 Засчитано")
before_v = sql(f"select verdict_text from bot_posts where visit_id = {vid}")
seen = len(TELEGRAM.calls)
sql(f"update visits set long_ok = true where id = {vid}")
ok_v = wait_long(f"select verdict_text <> $q${before_v}$q$ from bot_posts where visit_id = {vid}", "t")
after_v = sql(f"select verdict_text from bot_posts where visit_id = {vid}")
pts = lambda t: sum(int(x) for x in re.findall(r"\+(\d+)", t.split("\n")[0] if "Чемпионат" not in t else t.split("\n")[1]))
edits = [(int(p.get("chat_id") or 0), p.get("text") or "") for m, p in TELEGRAM.calls[seen:] if m == "editMessageText"]
check("Комиссия подтвердила долгую — в карточке и копии в чате лиги очки на 1 больше и «Долгая подтверждена Комиссией», просьбы ответить больше нет",
      ok_v and pts(after_v) == pts(before_v) + 1
      and any(c == league and after_v in t and "Долгая подтверждена Комиссией" in t and "кто-то из похода" not in t for c, t in edits)
      and any(c == ME and after_v in t and "Долгая подтверждена Комиссией" in t and "на её копию в чате лиги" not in t for c, t in edits), (before_v, after_v, edits[-2:]))
sql(f"delete from visits where id = {vid}")
was_comm = sql("select is_commission from players where nick = 'Леха'")
sql("update players set is_commission = true where nick = 'Леха'")
seen = len(TELEGRAM.calls)
vid, draft, mine_txt, copy_txt = dm_visit("Василевские 3ч", 1350)
notes = [p for m, p in TELEGRAM.calls[seen:] if m == "sendMessage" and "🔔 Поход от" in (p.get("text") or "")]
note_mid = int(sql(f"select message_id from bot_notifications where visit_id = {vid} and chat_id = {ME}") or 0)
check("кубок, долгая: уведомление Комиссии содержит только кнопки решения по походу",
      bool(notes) and all(f"{k}:{vid}" in str(notes[0]) for k in ("ok", "no")) and f"lk:{vid}" not in str(notes[0]), notes[:1])
def note_edits(seen, want):   # уведомление правит и кнопка, и триггер базы — кто успеет первым; ждём правку с нужным текстом
    for _ in range(40):
        got = [p for m, p in TELEGRAM.calls[seen:] if m == "editMessageText" and "🔔 Поход от" in (p.get("text") or "") and want in (p.get("text") or "")]
        if got: return got
        time.sleep(0.5)
    return []
seen = len(TELEGRAM.calls)
press_dm(f"lk:{vid}", ME, note_mid)
check("старая кнопка Комиссии не подтверждает долгую и убирается из уведомления",
      sql(f"select long_ok from visits where id = {vid}") == "f"
      and any(m == "answerCallbackQuery" and "ответ участника" in (p.get("text") or "") for m, p in TELEGRAM.calls[seen:])
      and any(m == "editMessageText" and p.get("message_id") == note_mid
              and f"ok:{vid}" in str(p) and f"lk:{vid}" not in str(p) for m, p in TELEGRAM.calls[seen:]),
      TELEGRAM.calls[seen:])
seen = len(TELEGRAM.calls)
press_dm(f"ok:{vid}", ME, note_mid)
check("Леха засчитывает свой поход в боте",
      sql(f"select status from visits where id = {vid}") == "ok"
      and sql(f"select p.nick from visits v join players p on p.id = v.moderated_by where v.id = {vid}") == "Леха")
after_ok = note_edits(seen, "Засчитано")
check("после засчитывания кнопок в уведомлении нет, долгая всё ещё ждёт ответа",
      bool(after_ok) and after_ok[-1]["reply_markup"]["inline_keyboard"] == []
      and sql(f"select long_ok from visits where id = {vid}") == "f", after_ok[-1:])
sql(f"delete from visits where id = {vid}")
seen = len(TELEGRAM.calls)
vid, draft, mine_txt, copy_txt = dm_visit("Василевские 2ч", 1360)
notes = [p for m, p in TELEGRAM.calls[seen:] if m == "sendMessage" and "🔔 Поход от" in (p.get("text") or "")]
check("…экспрессу кнопки долгой нет", bool(notes) and f"ok:{vid}" in str(notes[0]) and "lk:" not in str(notes[0]), notes[:1])
sql(f"delete from visits where id = {vid}")
sql(f"update players set is_commission = {'true' if was_comm == 't' else 'false'} where nick = 'Леха'")
# 26.11: на время кубка долгую подтверждает сам участник — ответом на сообщение о походе не раньше чем через 2,5 часа после поста
def cup_visit(hours, dur, src, crd):
    v = sql(f"""insert into visits (bath_id, entered_at, posted_at, duration_min, created_by, source)
                select 5, now() - interval '{hours} hours', now() - interval '{hours} hours', {dur}, id, 'bot' from players where nick = 'Леха' returning id""").splitlines()[0]
    sql(f"insert into visit_players (visit_id, player_id) select {v}, id from players where nick = 'Леха'")
    sql(f"insert into bot_posts (visit_id, chat_id, source_msg, card_msg, card_text, bath_id) values ({v}, {CHAT}, {src}, {crd}, 'карточка похода', 5)")
    return v
def answer_to(mid, to, text, who=ME, bot=False):
    upd = {"update_id": mid, "message": {"message_id": mid, "date": now(), "chat": {"id": CHAT, "type": "supergroup"},
           "from": {"id": who, "is_bot": False, "first_name": "X"}, "text": text,
           "reply_to_message": {"message_id": to, "chat": {"id": CHAT, "type": "supergroup"},
                                "from": {"id": 1, "is_bot": True, "username": "eblsu_bot"} if bot else {"id": who, "is_bot": False, "first_name": "X"}}}}
    s, _ = req("POST", "/functions/v1/tg-bot", upd, headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET})
    assert s == 200, s
long_ok = lambda v: sql(f"select long_ok from visits where id = {v}")
vid = cup_visit(3, 180, 7701, 7702)
answer_to(7710, 7701, "вышел", who=901)
check("кубок, долгая: ответ на пост от того, кого в походе не было, ничего не подтверждает", long_ok(vid) == "f")
answer_to(7711, 7701, "не долгая вышла")
check("…«не долгая» — тоже", long_ok(vid) == "f")
seen = len(TELEGRAM.calls)
answer_to(7712, 7701, "вышел, было жарко")
out = TELEGRAM.calls[seen:]
check("…участник ответил на свой пост через 2,5 часа — долгая подтверждена, на ответе 🔥, в карточке «подтверждена ответом» и ник",
      long_ok(vid) == "t" and any(m == "setMessageReaction" and int(p.get("message_id") or 0) == 7712 and "🔥" in str(p) for m, p in out)
      and any(m == "editMessageText" and int(p.get("message_id") or 0) == 7702 and "Долгая подтверждена ответом через 2,5 часа — Леха" in (p.get("text") or "")
              and "подтверждена Комиссией" not in (p.get("text") or "") for m, p in out), out)
sql(f"update visits set long_ok = false where id = {vid}")
wait(f"select long_note is null from bot_posts where visit_id = {vid}", "t")
check("…Комиссия сняла подтверждение — строка про ответ из карточки ушла", sql(f"select long_note is null from bot_posts where visit_id = {vid}") == "t")
sql(f"delete from visits where id = {vid}")
vid = cup_visit(1, 180, 7721, 7722)
answer_to(7730, 7721, "сидим")
check("…ответ раньше 2,5 часов не подтверждает", long_ok(vid) == "f")
sql(f"delete from visits where id = {vid}")
vid = cup_visit(9, 180, 7741, 7742)
answer_to(7750, 7741, "вышел")
check("…и позже 8 часов — тоже", long_ok(vid) == "f")
sql(f"delete from visits where id = {vid}")
vid = cup_visit(3, 60, 7761, 7762)
answer_to(7770, 7762, "хорошо посидели", bot=True)
check("…экспресс: ответ на карточку без слова «долгая» — просто разговор", long_ok(vid) == "f" and dur(vid) == 60)
answer_to(7771, 7762, "долгая", bot=True)
check("…экспресс: «долгая» ответом на карточку через 2,5 часа — поход долгий и сразу подтверждён", long_ok(vid) == "t" and dur(vid) > 150)
sql(f"delete from visits where id = {vid}")
vid, draft, mine_txt, copy_txt = dm_visit("Василевские 2ч", 1320)
check("…экспрессу про подтверждение не пишем", "после подтверждения" not in draft + mine_txt + copy_txt and "Ушло в Комиссию" in mine_txt, (draft, mine_txt, copy_txt))
sql(f"delete from visits where id = {vid}"); sql("delete from settings where key = 'long_confirm'")
vid, draft, mine_txt, copy_txt = dm_visit("Василевские 3ч", 1330)
check("…вне кубка долгой — тоже", "после подтверждения" not in draft + mine_txt + copy_txt and "долгая, больше 2,5 ч" in mine_txt, (draft, mine_txt, copy_txt))
sql(f"delete from visits where id = {vid}"); sql("delete from bot_sessions")

print("Уточнение длительности на доверии")
bath = sql("insert into baths (name, status, type) values ('Тест-Уточнение-Экспресс', 'ok', 'public') returning id").splitlines()[0]
vid = cup_visit(1, 180, 7781, 7782)
sql(f"update visits set bath_id = {bath} where id = {vid}")
sql(f"insert into visit_players (visit_id, player_id, duration_min) select {vid}, id, 120 from players where nick = 'Ден'")
sql(f"update visits set status = 'ok', moderated_by = (select id from players where nick = 'Витёк') where id = {vid}")
wait(f"select left(coalesce(verdict_text, ''), 11) from bot_posts where visit_id = {vid}", "👍 Засчитано")
req("POST", "/functions/v1/recompute", {})
def long_points():
    return sql(f"""select coalesce(string_agg(nick, ',' order by nick), '') from visit_points
                   where visit_id = {vid} and lines @> '[["long",1]]'::jsonb""")

check("долгая засчитана сразу; у участника с отдельным экспрессом балла нет", long_points() == "Леха" and long_ok(vid) == "f")
answer_to(7783, 7782, "я не долгая", who=901, bot=True)
check("личное уточнение не меняет общую длительность", dur(vid) == 180)
answer_to(7784, 7781, "нет, не долгая, экспресс", who=901)
check("ответ участника на пост делает поход экспрессом и снимает балл", dur(vid) == 120 and long_points() == ""
      and "Экспресс — уточнил Ден" in sql(f"select long_note from bot_posts where visit_id = {vid}"))
answer_to(7785, 7782, "долгая была", bot=True)
check("уточнение на карточке возвращает балл без подтверждения, отдельный экспресс остаётся",
      dur(vid) > 150 and long_ok(vid) == "f" and long_points() == "Леха")
sql(f"update visits set entered_at = now() - interval '9 hours' where id = {vid}")
answer_to(7786, 7781, "экспресс")
check("после 8 часов участник не меняет общую длительность", dur(vid) > 150 and long_points() == "Леха")
sql(f"delete from visits where id = {vid}")
sql(f"delete from baths where id = {bath}")

print("Диагностика")
diag = req("GET", "/functions/v1/tg-bot?diag=1")[1]
check("?diag отдаёт из журнала только время и тип", all(set(e) <= {"at", "kind"} for e in diag.get("log") or []), diag)
check("?diag показывает, видит ли бот все сообщения группы", diag.get("reads_all") is True, diag)
print("Готово.")
