"""Сквозная проверка бэкенда на локальном стенде: вход через Telegram, права (RLS), журнал походов, модерация, пересчёт очков, точки бань.

Перед запуском:  supabase start && supabase db reset && supabase functions serve --env-file supabase/functions/.env
Запуск:          python3 tests/test_backend.py
Тест пишет в локальную базу; после него удобно сделать `supabase db reset`.
"""
import json, re, urllib.parse, urllib.request, urllib.error, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from local import KEY, check, link, login, now, player_id, req, sql, tg_payload

print("Вход через Telegram")
bad = tg_payload(1, "x"); bad["hash"] = "0" * 64
check("поддельная подпись отклоняется", req("POST", "/functions/v1/tg-login", bad)[0] == 401)
check("данные входа старше часа не принимаются",
      req("POST", "/functions/v1/tg-login", tg_payload(1, "x", auth_date=str(now() - 2 * 3600)))[0] == 401)
r, stranger = login(1001, "stranger")
check("новый человек входит без привязки", r["nick"] is None)
check("журнал ему не виден", req("GET", "/rest/v1/visits?select=id", token=stranger)[1] == [])
check("заявка «это я» принимается", req("POST", "/rest/v1/rpc/claim_nick", {"p_nick": "Леха"}, token=stranger)[0] == 204)
check("отметить поход без привязки нельзя",
      req("POST", "/rest/v1/visits", {"bath_id": 2, "entered_at": "2026-09-26T10:00:00+03", "duration_min": 120, "created_by": player_id("Леха")}, token=stranger)[0] == 403)

link("Шурик", "shurik_tg"); link("Витёк", "vitek_tg")
r, shurik = login(2002, "Shurik_TG")
check("привязка по username, регистр не важен", r["nick"] == "Шурик", r)
r, vitek = login(3003, "vitek_tg")
check("Витёк — Комиссия", sql("select is_commission from players where nick='Витёк'") == "t")
# «_» и «%» в ilike — шаблоны: «m_ks1987» не должен войти в заранее вписанный «maks1987»
link("Макс", "maks1987")
r, _ = login(4004, "m_ks1987")
r2, _ = login(4005, "maks198%")
check("username сверяется точно: «_» и «%» не шаблоны, чужой аккаунт не захватить",
      r["nick"] is None and r2["nick"] is None and sql("select tg_id is null from player_accounts where tg_username = 'maks1987'") == "t", (r, r2))

print("Вход кодом из бота")
MAC = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36"}
new_code = lambda: req("POST", "/functions/v1/tg-login?code=new", {}, headers=MAC)[1]
poll = lambda c, secret=None: req("POST", "/functions/v1/tg-login?code=poll", {"code": c["code"], "secret": secret or c["secret"]})
confirm = lambda c, tg_id, username: sql(f"update login_codes set tg_id = {tg_id}, tg_username = '{username}', tg_name = 'Тест', confirmed_at = now() where code = '{c['code']}'")
c = new_code()
check("сайт заводит код: шесть знаков и секрет опроса",
      re.fullmatch(r"[A-Z0-9]{6}", c.get("code", "")) and re.fullmatch(r"[0-9a-f]{64}", c.get("secret", "")), c)
check("в базе — хэш секрета, а не он сам, и откуда входят (бот это покажет)",
      sql(f"select secret_hash <> '{c['secret']}' and device = 'Chrome, Mac' from login_codes where code = '{c['code']}'") == "t")
check("пока в боте не подтвердили — сайт ждёт", poll(c) == (200, {"pending": True}), poll(c))
check("код виден на экране и в QR, но опросить его без секрета нельзя", poll(c, "0" * 64)[0] == 404)
check("коды снаружи не читаются", req("GET", "/rest/v1/login_codes?select=code")[0] in (401, 403))
confirm(c, 2002, "Shurik_TG")
s, r = poll(c)
check("подтвердили в боте — сайт получает сессию того, кто подтвердил",
      s == 200 and r.get("nick") == "Шурик" and req("POST", "/auth/v1/verify", {"type": "magiclink", "token_hash": r.get("token_hash")})[0] == 200, (s, r))
check("второй раз по тому же коду не войти", poll(c)[0] == 410)
c = new_code(); confirm(c, 2002, "Shurik_TG")
with ThreadPoolExecutor(2) as ex:
    both = sorted(ex.map(lambda _: poll(c)[0], range(2)))
check("два опроса разом (вкладка проснулась) — сессию получает только один", both == [200, 410], both)
c = new_code(); sql(f"update login_codes set denied_at = now() where code = '{c['code']}'")
check("«Нет» в боте — сайт перестаёт ждать", poll(c)[0] == 403)
c = new_code(); sql(f"update login_codes set expires_at = now() - interval '1 second' where code = '{c['code']}'")
check("код живёт 10 минут", poll(c)[0] == 410)

print("Права")
# В январе таблица пуста до первого похода. Даём ей участника и проверяем чтение его строки.
entered = datetime.fromtimestamp(now(), timezone(timedelta(hours=3)))
season = entered.year
first = sql("insert into visits (bath_id, entered_at, duration_min, created_by, status) select 3, now(), 120, id, 'ok' from players where nick='Арс' returning id").splitlines()[0]
sql(f"insert into visit_players (visit_id,player_id) select {first},created_by from visits where id={first}")
req("POST", "/functions/v1/recompute", {})
me, vit, leha = player_id("Шурик"), player_id("Витёк"), player_id("Леха")
check("аноним видит таблицу", {"nick": "Арс"} in req("GET", "/rest/v1/standings?select=nick")[1])
s, bp = req("GET", "/rest/v1/rpc/boot_public")
check("всё общее для первого экрана — одним запросом и гостю: бани, посещения, таблица, отзывы, цены, пиво, участники, кубок, итоги недель, сезоны архива",
      s == 200 and isinstance(bp, dict) and bp.get("season") == season and set(bp) == {"season", "baths", "counts", "standings", "reviews", "prices", "beer", "players", "cup", "week_posts", "seasons"}
      and len(bp["baths"]) > 100 and len(bp["counts"]) > 100 and any(r["nick"] == "Арс" for r in bp["standings"]) and len(bp["players"]) > 0, (s, list(bp) if isinstance(bp, dict) else bp))
sql(f"delete from visits where id={first}")
# архив сезонов (24.11): список сезонов — в первом запросе, сам сезон гость читает по запросу, писать в архив не может
sa = req("GET", "/rest/v1/season_archive?season=eq.2025&select=season,standings,cup,rules")[1]
check("архив: в списке все завершённые сезоны с 2023 года; гостю виден снимок — 33 участника, первый Ден с 662,6, обладатели кубка, 17 пунктов положения",
      bp["seasons"] == list(range(season - 1, 2022, -1)) and len(sa) == 1 and len(sa[0]["standings"]) == 33 and sa[0]["standings"][0]["nick"] == "Ден" and sa[0]["standings"][0]["total"] == 662.6
      and sa[0]["cup"]["winners"] == ["Хвост", "Денис"] and len(sa[0]["rules"]["items"]) == 17, bp["seasons"])
check("архив: гость не может его править", req("PATCH", "/rest/v1/season_archive?season=eq.2025", {"cup": None})[0] in (401, 403))
check("…отклонённые бани в нём гостю не видны, как и в обычном запросе", all(b["status"] != "rejected" for b in bp["baths"]))
s2, bp2 = req("GET", "/rest/v1/rpc/boot_public?apikey=" + urllib.parse.quote(KEY))
check("…и с ключом в адресе (ранний запрос из index.html, 16.10) — тот же ответ", s2 == 200 and isinstance(bp2, dict) and set(bp2) == set(bp), s2)
s, counts = req("GET", "/rest/v1/rpc/bath_counts_all")
check("посещения бань для карты — одним запросом, все строки представления",
      s == 200 and len(counts) == int(sql("select count(*) from bath_counts")) > 1000, (s, len(counts) if isinstance(counts, list) else counts))
s, body = req("GET", "/rest/v1/visits?select=id")
check("аноним не видит журнал", s != 200 or body == [], (s, body))
check("поход от чужого имени запрещён",
      req("POST", "/rest/v1/visits", {"bath_id": 3, "entered_at": "2026-09-26T10:00:00+03", "duration_min": 120, "created_by": vit}, token=shurik)[0] == 403)

print("Поход, модерация и очки")
if season == 2026:
    sql("update settings set value = '39' where key = 'cutover_week'")  # чтобы тестовый поход этой недели считал портал
# хвосты упавших прогонов (бот и бэкенд падают на первой ошибке, не убрав свои походы в тестовую баню) — сначала убираем:
# иначе очки «уникальной» и компании считаются уже не с нуля (20.10). Сид стенда старше суток — его не трогаем
sql("delete from visits where bath_id = 5 and created_at > now() - interval '1 day'")
# точка отсчёта — свежий пересчёт: прошлые прогоны тестов засчитывали и удаляли походы, не пересчитывая таблицу
req("POST", "/functions/v1/recompute", {})
before = {n: float(sql(f"select total from standings where nick='{n}'") or 0) for n in ("Шурик", "Витёк", "Леха")}
gain0 = {n: float(sql(f"select week_gain from standings where nick='{n}'") or 0) for n in before}
s, v = req("POST", "/rest/v1/visits", {"bath_id": 5, "entered_at": entered.isoformat(), "duration_min": 180, "created_by": me},
           token=shurik, headers={"Prefer": "return=representation"})
check("Шурик отмечает поход", s == 201, v)
vid = v[0]["id"]
s, _ = req("POST", "/rest/v1/visit_players", [{"visit_id": vid, "player_id": me},
                                              {"visit_id": vid, "player_id": vit}], token=shurik)
check("и компанию", s == 201)
sql(f"insert into visit_players (visit_id, player_id) values ({vid}, '{leha}')")
check("сам засчитать не может", req("PATCH", f"/rest/v1/visits?id=eq.{vid}", {"status": "ok"}, token=shurik, headers={"Prefer": "return=representation"})[1] == [])
check("Комиссия засчитывает поход",
      req("PATCH", f"/rest/v1/visits?id=eq.{vid}", {"status": "ok", "moderated_by": vit}, token=vitek,
          headers={"Prefer": "return=representation"})[1][0]["status"] == "ok")
# Лехи не было в бане, чтобы проверка не прошла по старому исключению для всей Комиссии
cv = sql(f"insert into visits (bath_id, entered_at, duration_min, created_by) values (5, now() - interval '1 hour', 60, '{me}') returning id").splitlines()[0]
sql(f"insert into visit_players (visit_id, player_id) values ({cv}, '{me}'), ({cv}, '{vit}')")
s, r = req("PATCH", f"/rest/v1/visits?id=eq.{cv}", {"status": "ok", "moderated_by": vit}, token=vitek, headers={"Prefer": "return=representation"})
check("Витёк засчитывает свой поход без Лехи", s == 200 and bool(r) and r[0]["status"] == "ok", (s, r))
check("журнал попыток снаружи не читается", req("GET", "/rest/v1/compliance_blocks?select=id", token=vitek)[0] in (401, 403))
sql(f"delete from visits where id = {cv}")
check("пересчёт проходит", req("POST", "/functions/v1/recompute", {})[1]["ok"])
with ThreadPoolExecutor(4) as ex:
    runs = list(ex.map(lambda _: req("POST", "/functions/v1/recompute", {}), range(4)))
check("параллельные пересчёты не сталкиваются", all(s == 200 and b["ok"] for s, b in runs), runs)
pts = {p["nick"]: p for p in req("GET", f"/rest/v1/visit_points?visit_id=eq.{vid}&select=nick,total,lines", token=shurik)[1]}
check("очки по регламенту записаны каждому", set(pts) == {"Шурик", "Витёк", "Леха"}, pts)
check("компания из трёх — К у всех", all(any(l[0] == "company" for l in p["lines"]) for p in pts.values()))
check("долгий у всей компании, без фото", all(any(l[0] == "long" for l in p["lines"]) for p in pts.values()))
after = {n: float(sql(f"select total from standings where nick='{n}'")) for n in before}
check("таблица выросла ровно на очки похода", all(abs(after[n] - before[n] - float(pts[n]["total"])) < 0.01 for n in before), (before, after))
gain1 = {n: float(sql(f"select week_gain from standings where nick='{n}'")) for n in before}
check("…и «набрано за неделю» (движение ▲▼ в таблице) — тоже: поход отмечен на этой неделе",
      all(abs(gain1[n] - gain0[n] - float(pts[n]["total"])) < 0.01 for n in before), (gain0, gain1))
# 18.10: своя длительность участника — Леха ушёл раньше (экспресс), Шурик и Витёк — долгую; компания у всех троих
sql(f"update visit_players set duration_min = 120 where visit_id = {vid} and player_id = '{leha}'")
req("POST", "/functions/v1/recompute", {})
pts2 = {p["nick"]: p for p in req("GET", f"/rest/v1/visit_points?visit_id=eq.{vid}&select=nick,total,lines", token=shurik)[1]}
check("своя длительность: у Лехи экспресс — без +1 за долгий, у Шурика и Витька долгий, компания К у всех",
      not any(l[0] == "long" for l in pts2["Леха"]["lines"]) and all(any(l[0] == "long" for l in pts2[n]["lines"]) for n in ("Шурик", "Витёк"))
      and all(any(l[0] == "company" for l in p["lines"]) for p in pts2.values()), pts2)
row = f"/rest/v1/visit_players?visit_id=eq.{vid}&player_id=eq.{leha}"
s1, r1 = req("PATCH", row, {"duration_min": 180}, token=shurik, headers={"Prefer": "return=representation"})
s2, r2 = req("PATCH", row, {"duration_min": 180}, token=vitek, headers={"Prefer": "return=representation"})
check("длительность участника правит Комиссия, сам участник — нет", (s1 >= 400 or r1 == []) and s2 == 200 and r2 and r2[0]["duration_min"] == 180, (s1, r1, s2, r2))
check("…и только её: перенести участника в другой поход нельзя даже Комиссии",
      req("PATCH", row, {"visit_id": vid + 100000}, token=vitek)[0] >= 400 and req("PATCH", row, {"duration_min": 30}, token=vitek)[0] >= 400)
sql(f"update visit_players set duration_min = null where visit_id = {vid}"); req("POST", "/functions/v1/recompute", {})

print("Журнал: служебные поля и компания")
other = sql(f"insert into visits (bath_id, entered_at, duration_min, created_by, status) values (6, '2026-09-26T09:00:00+03', 120, '{leha}', 'ok') returning id").splitlines()[0]
s, _ = req("PATCH", f"/rest/v1/visit_players?visit_id=eq.{vid}&player_id=eq.{me}", {"visit_id": int(other)}, token=shurik)
check("в чужой засчитанный поход себя не переписать", s in (401, 403) and sql(f"select count(*) from visit_players where visit_id = {other}") == "0", s)
sql(f"delete from visits where id = {other}")
s, v = req("POST", "/rest/v1/visits", {"bath_id": 6, "entered_at": "2026-09-26T12:00:00+03", "duration_min": 120, "created_by": me,
           "posted_at": "2026-01-05T12:00:00+03", "source": "bot", "tg_link": "https://t.me/c/1/2", "long_asked_at": "2026-09-26T10:00:00Z"},
           token=shurik, headers={"Prefer": "return=representation"})
fresh = s == 201 and abs(datetime.fromisoformat(v[0]["posted_at"]).timestamp() - time.time()) < 120
check("служебные поля ставит база: время отметки — сейчас, источник — сайт, без ссылки и «Долгая была?»",
      fresh and v[0]["source"] == "site" and v[0]["tg_link"] is None and v[0]["long_asked_at"] is None, v)
if s == 201: sql(f"delete from visits where id = {v[0]['id']}")

print("Поход с сайта одной транзакцией")
future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
def submit(token, **kw):
    body = {"p_bath_id": None, "p_new_bath": None, "p_bath_type": None, "p_entered_at": entered.isoformat(),
            "p_duration_min": 120, "p_companions": [], **kw}
    return req("POST", "/rest/v1/rpc/submit_visit", body, token=token)
check("без входа нельзя", submit(None, p_bath_id=22)[0] in (401, 403))
s, r = submit(stranger, p_bath_id=22)
check("без привязки к нику нельзя", s >= 400 and "участники лиги" in str(r), r)
check("баня — ровно одна: из справочника или новая", submit(shurik)[0] >= 400 and submit(shurik, p_bath_id=22, p_new_bath={"name": "Баня Х"})[0] >= 400)
check("меньше часа, заход в будущем, не этот сезон — не принимается",
      submit(shurik, p_bath_id=22, p_duration_min=30)[0] >= 400 and submit(shurik, p_bath_id=22, p_entered_at=future)[0] >= 400
      and submit(shurik, p_bath_id=22, p_entered_at=f"{season-1}-12-31T23:59:00+03:00")[0] >= 400)
submit(shurik, p_new_bath={"name": "Баня-призрак"}, p_duration_min=30)
check("сорвалось — и новой бани не осталось", sql("select count(*) from baths where name = 'Баня-призрак'") == "0")
sql("update baths set type = null where id = 22")
s, r = submit(shurik, p_bath_id=22, p_bath_type="spa", p_companions=[vit, me, vit, "00000000-0000-0000-0000-000000000000"])
check("поход, тип бани и компания — одним вызовом", s == 200 and r.get("bath_id") == 22, (s, r))
v2 = r["visit_id"]
check("компания: автор и Витёк — без повторов и неизвестных id",
      sql(f"select string_agg(p.nick, ',' order by p.nick) from visit_players vp join players p on p.id = vp.player_id where visit_id = {v2}") == "Витёк,Шурик")
check("поход от автора, с сайта, ждёт Комиссию", sql(f"select source || '/' || status || '/' || (created_by = '{me}') from visits where id = {v2}") == "site/pending/true")
check("пустой тип бани заполнен со слов автора", sql("select type from baths where id = 22") == "spa")
s, r3 = submit(shurik, p_bath_id=22, p_duration_min=180, p_companions=[vit, leha], p_durations={vit: 120, leha: 180})
check("своя длительность попутчиков с сайта: у Витька экспресс записан, у Лехи — как у похода (пусто)", s == 200 and sql(
    f"select string_agg(p.nick || '=' || coalesce(vp.duration_min::text, '—'), ',' order by p.nick) from visit_players vp join players p on p.id = vp.player_id where visit_id = {r3['visit_id']}")
    == "Витёк=120,Леха=—,Шурик=—", (s, r3))
sql(f"delete from visits where id = {r3['visit_id']}")
s, r = submit(shurik, p_new_bath={"name": "  Тестовая баня на Валдае ", "country": "Россия", "region": "Новгородская обл", "type": "public",
                                  "lat": 57.98, "lng": 33.25, "precision": "exact"})
check("новая баня — на модерации, от автора, с точкой", s == 200 and sql(
    f"select name || '/' || status || '/' || type || '/' || precision || '/' || (created_by = '{me}') from baths where id = {r['bath_id']}")
    == "Тестовая баня на Валдае/pending/public/exact/true", (s, r))
check("пустое название новой бани не принимается", submit(shurik, p_new_bath={"name": "  "})[0] >= 400)
sql(f"delete from visits where id in ({v2}, {r['visit_id']})"); sql(f"delete from baths where id = {r['bath_id']}")

print("Комиссия заводит поход за участника (только на сайте)")
s, r = submit(shurik, p_bath_id=22, p_player=vit)
check("участник за другого — нельзя", s >= 400 and "только Комиссия" in str(r), r)
s, r = submit(vitek, p_bath_id=22, p_player=me, p_companions=[leha])
check("Комиссия заводит поход Шурика, сама в бане не была", s == 200, (s, r))
v3 = r.get("visit_id")
check("поход — Шурика, внёс Витёк, ждёт Комиссию",
      sql(f"select (created_by = '{me}') || '/' || (entered_by = '{vit}') || '/' || status from visits where id = {v3}") == "true/true/pending")
check("в компании Шурик и Леха, Витька нет",
      sql(f"select string_agg(p.nick, ',' order by p.nick) from visit_players vp join players p on p.id = vp.player_id where visit_id = {v3}") == "Леха,Шурик")
s, r = submit(vitek, p_bath_id=22)
v4 = r.get("visit_id")
check("за себя Комиссия — как все, без пометки «внёс»", s == 200 and sql(f"select entered_by is null from visits where id = {v4}") == "t", (s, r))
s, v = req("POST", "/rest/v1/visits", {"bath_id": 22, "entered_at": "2026-09-29T12:00:00+03", "duration_min": 120, "created_by": me, "entered_by": vit},
           token=shurik, headers={"Prefer": "return=representation"})
check("участник не подпишет свой поход «внёс Витёк»", s == 201 and v[0]["entered_by"] is None, (s, v))
sql(f"delete from visits where id in ({v3}, {v4}, {v[0]['id'] if s == 201 else 0})")

print("Тип бани со слов участника")
sql("update baths set type = null where id = 20"); sql("update baths set type = 'spa' where id = 21")
rpc = lambda bath, t, token: req("POST", "/rest/v1/rpc/suggest_bath_type", {"p_bath": bath, "p_type": t}, token=token)[0]
check("участник размечает баню без типа", rpc(20, "public", shurik) == 204 and sql("select type from baths where id = 20") == "public")
check("размеченный тип участник не меняет", rpc(21, "public", shurik) == 204 and sql("select type from baths where id = 21") == "spa")
check("выдуманный тип не принимается", rpc(20, "banya", shurik) >= 400)
check("без входа нельзя", req("POST", "/rest/v1/rpc/suggest_bath_type", {"p_bath": 20, "p_type": "public"})[0] in (401, 403))
t23 = sql("select coalesce(type, 'null') from baths where id = 23")
sql("update baths set type = null, status = 'rejected' where id = 23")
check("отклонённой бане тип не ставится — ни так, ни с походом",
      rpc(23, "public", shurik) == 204 and submit(shurik, p_bath_id=23, p_bath_type="public")[0] >= 400
      and sql("select coalesce(type, '') from baths where id = 23") == "")
sql(f"update baths set status = 'ok', type = {t23 if t23 == 'null' else repr(t23)} where id = 23")

print("Повтор бани в те же сутки")
# движок сам не срезает (баню часто кидают за прошлый день): засчитала Комиссия оба похода — очки за оба
if season == 2026:
    sql("update settings set value = '39' where key = 'cutover_week'")
sh = player_id("Шурик")
r1 = sql(f"insert into visits (bath_id, entered_at, duration_min, created_by, status) values (9, date_trunc('day', now() at time zone 'Europe/Moscow') at time zone 'Europe/Moscow' + interval '10 hours', 120, '{sh}', 'ok') returning id").splitlines()[0]
r2 = sql(f"insert into visits (bath_id, entered_at, duration_min, created_by, status) values (9, date_trunc('day', now() at time zone 'Europe/Moscow') at time zone 'Europe/Moscow' + interval '11 hours', 120, '{sh}', 'ok') returning id").splitlines()[0]
sql(f"insert into visit_players (visit_id, player_id) values ({r1}, '{sh}'), ({r2}, '{sh}')")
req("POST", "/functions/v1/recompute", {})
check("два засчитанных похода в одну баню за сутки — очки за оба (решает Комиссия, не движок)",
      sql(f"select count(*) from visit_points where visit_id in ({r1}, {r2})") == "2")
sql(f"delete from visits where id in ({r1}, {r2})")
if season == 2026:
    sql("update settings set value = '40' where key = 'cutover_week'")
req("POST", "/functions/v1/recompute", {})

print("Новая баня и отказ по походу")
nb = sql("insert into baths (name, status, created_by) select 'Кандидат Боровенка', 'pending', id from players where nick='Шурик' returning id").splitlines()[0]
cv = sql(f"insert into visits (bath_id, entered_at, duration_min, created_by) select {nb}, now() - interval '3 hours', 120, id from players where nick='Шурик' returning id").splitlines()[0]
sql(f"update visits set status = 'rejected' where id = {cv}")
check("отклонили единственный поход в новую баню — баня тоже отклонена", sql(f"select status from baths where id = {nb}") == "rejected")
sql(f"update visits set status = 'pending' where id = {cv}")
check("вернули поход — баня снова ждёт решения", sql(f"select status from baths where id = {nb}") == "pending")
sql(f"update visits set bath_id = 5 where id = {cv}")
check("перенесли поход в другую баню — кандидат без походов отклонён", sql(f"select status from baths where id = {nb}") == "rejected")
check("баня из справочника от отказа не страдает", sql("select status from baths where id = 5") == "ok")
sql(f"delete from visits where id = {cv}"); sql(f"delete from baths where id = {nb}")

print("Цена бани")
price = lambda bath, p, cur, dur, token, weekend=None, before=None: req("POST", "/rest/v1/rpc/submit_bath_price",
    {"p_bath_id": bath, "p_price": p, "p_currency": cur, "p_duration_min": dur, "p_is_weekend": weekend, "p_before_time": before}, token=token)
check("без входа нельзя", price(7, 1000, None, None, None)[0] in (401, 403))
s, r = price(7, 1000, None, None, shurik)
check("первая цена — новая запись, валюта по умолчанию рубль, будни/выходной и время не указаны",
      s == 200 and r is not None and sql(f"select price::int || '/' || currency || '/' || coalesce(is_weekend::text, 'null') || '/' || coalesce(before_time::text, 'null') from bath_prices where id = {r}") == "1000/RUB/null/null", (s, r))
s2, r2 = price(7, 1000, None, None, vitek)
check("та же цена от другого участника — не дублируем", s2 == 200 and r2 is None and sql("select count(*) from bath_prices where bath_id = 7") == "1", (s2, r2))
s3, r3 = price(7, 1200, None, None, shurik)
check("цена изменилась — новая строка, старая осталась (история)", s3 == 200 and r3 is not None and sql("select count(*) from bath_prices where bath_id = 7") == "2", (s3, r3))
s4, r4 = price(7, 1200, "usd", None, shurik)
check("другая валюта — отдельная история, не путается с рублями", s4 == 200 and r4 is not None and sql("select count(*) from bath_prices where bath_id = 7 and currency = 'USD'") == "1", (s4, r4))
s5, r5 = price(7, 1200, None, None, shurik, weekend=True, before="16:00")
check("та же цена, но будни/выходной или время другое — отдельная история, не дубль", s5 == 200 and r5 is not None and sql("select count(*) from bath_prices where bath_id = 7") == "4", (s5, r5))
s6, r6 = price(7, 1200, None, None, shurik, weekend=True, before="16:00")
check("будни/выходной и время совпали — дубль не пишем", s6 == 200 and r6 is None and sql("select count(*) from bath_prices where bath_id = 7") == "4", (s6, r6))
check("цена не больше нуля не принимается", price(7, 0, None, None, shurik)[0] >= 400)
check("время не больше нуля не принимается", price(7, 500, None, 0, shurik)[0] >= 400)
sql("update baths set status = 'rejected' where id = 7")
check("отклонённой бане цену не добавить", price(7, 500, None, None, shurik)[0] >= 400)
sql("update baths set status = 'ok' where id = 7")
sql("delete from bath_prices where bath_id = 7")

print("Цена пива")
beer = lambda bath, p, cur, token: req("POST", "/rest/v1/rpc/submit_beer_price", {"p_bath_id": bath, "p_price": p, "p_currency": cur}, token=token)
check("без входа нельзя", beer(7, 300, None, None)[0] in (401, 403))
s, r = beer(7, 300, None, shurik)
check("первая цена пива — новая запись, валюта по умолчанию рубль", s == 200 and r is not None and sql(f"select price::int || '/' || currency from bath_beer_prices where id = {r}") == "300/RUB", (s, r))
s2, r2 = beer(7, 300, None, vitek)
check("та же цена пива от другого участника — не дублируем", s2 == 200 and r2 is None and sql("select count(*) from bath_beer_prices where bath_id = 7") == "1", (s2, r2))
s3, r3 = beer(7, 350, None, shurik)
check("цена пива изменилась — новая строка, старая осталась (история)", s3 == 200 and r3 is not None and sql("select count(*) from bath_beer_prices where bath_id = 7") == "2", (s3, r3))
s4, r4 = beer(7, 350, "usd", shurik)
check("другая валюта — отдельная история пива, не путается с рублями", s4 == 200 and r4 is not None and sql("select count(*) from bath_beer_prices where bath_id = 7 and currency = 'USD'") == "1", (s4, r4))
check("цена пива не больше нуля не принимается", beer(7, 0, None, shurik)[0] >= 400)
sql("update baths set status = 'rejected' where id = 7")
check("отклонённой бане цену пива не добавить", beer(7, 300, None, shurik)[0] >= 400)
sql("update baths set status = 'ok' where id = 7")
sql("delete from bath_beer_prices where bath_id = 7")

print("Пары и часы работы")
steam = lambda bath, times, every, token: req("POST", "/rest/v1/rpc/submit_bath_steam", {"p_bath_id": bath, "p_times": times, "p_every_min": every}, token=token)
hours = lambda bath, o, c, token: req("POST", "/rest/v1/rpc/submit_bath_hours", {"p_bath_id": bath, "p_open": o, "p_close": c}, token=token)
sched = lambda: req("POST", "/rest/v1/rpc/bath_schedule_of", {"p_bath": 7})[1]
check("без входа пары не внести", steam(7, ["14:00"], 60, None)[0] in (401, 403))
check("без входа часы не внести", hours(7, "10:00", "22:00", None)[0] in (401, 403))
s, r = steam(7, ["16:00", "14:00", "15:00", "14:00"], 60, shurik)
check("пары — новая запись, по порядку и без повторов", s == 200 and r is not None
      and sql(f"select times::text from bath_schedule where id = {r}") == "{14:00:00,15:00:00,16:00:00}", (s, r))
s2, r2 = steam(7, ["14:00", "15:00", "16:00"], 60, vitek)
check("те же пары от другого участника — не дублируем", s2 == 200 and r2 is None, (s2, r2))
s3, r3 = steam(7, ["14:00", "16:00"], 120, shurik)
check("пары изменились — новая строка, старая осталась", s3 == 200 and r3 is not None and sql("select count(*) from bath_schedule where bath_id = 7 and kind = 'steam'") == "2", (s3, r3))
check("неподдерживаемый интервал не принимается", steam(7, ["14:00"], 30, shurik)[0] >= 400)
check("пустые пары не принимаются", steam(7, [], None, shurik)[0] >= 400)
s, r = hours(7, "10:00", "23:00", shurik)
check("часы работы — новая запись", s == 200 and r is not None, (s, r))
check("те же часы ещё раз — не дублируем", hours(7, "10:00", "23:00", vitek)[1] is None)
check("без закрытия часы не принимаются", hours(7, "10:00", None, shurik)[0] >= 400)
sc = sched()
check("гость видит последние пары и часы", sc.get("steam", {}).get("times") == ["14:00", "16:00"] and sc["steam"]["every_min"] == 120
      and sc.get("hours", {}).get("open") == "10:00" and sc["hours"]["close"] == "23:00", sc)
steam_days = lambda times, every, days, token: req("POST", "/rest/v1/rpc/submit_bath_steam",
    {"p_bath_id": 7, "p_times": times, "p_every_min": every, "p_days": days}, token=token)
check("новый ввод паров тоже закрыт без входа", steam_days(["14:15"], 90, [1, 2, 3, 4, 5], None)[0] in (401, 403))
check("пары раз в полтора часа с любыми минутами принимаются",
      steam_days(["14:15", "15:45", "17:15"], 90, [1, 2, 3, 4, 5], shurik)[0] == 200)
check("выходные принимают своё расписание",
      steam_days(["12:10", "14:35"], None, [6, 7], shurik)[0] == 200)
week = sched()["steam_week"]
check("будни и выходные не перезаписывают друг друга",
      all(week[str(d)]["times"] == ["14:15", "15:45", "17:15"] and week[str(d)]["every_min"] == 90 for d in range(1, 6))
      and all(week[str(d)]["times"] == ["12:10", "14:35"] for d in (6, 7)), week)
check("порядок дней и повтор времени не создают дубликат",
      steam_days(["17:15", "14:15", "15:45", "14:15"], 90, [5, 4, 3, 2, 1, 1], vitek)[1] is None)
check("неверные и пустые дни отклоняются", all(steam_days(["14:00"], 60, days, shurik)[0] >= 400 for days in ([], [0], [8], [None])))
check("прежний вызов обновляет все дни после раздельного расписания", steam(7, ["13:10", "14:40"], 90, shurik)[0] == 200
      and all(x["times"] == ["13:10", "14:40"] for x in sched()["steam_week"].values()))
sql("update baths set status = 'rejected' where id = 7")
check("отклонённой бане пары не добавить", steam(7, ["12:00"], None, shurik)[0] >= 400)
sql("update baths set status = 'ok' where id = 7")
sql("delete from bath_schedule where bath_id = 7")

print("Ночной бэкап и восстановление")
dry = req("GET", "/functions/v1/backup?dry=1")[1]
check("бэкап видит все таблицы public и сколько в них строк", dry.get("tables", {}).get("baths") == int(sql("select count(*) from baths")), dry)
# полный круг без Яндекса: копия локальной базы в формате бэкапа → портим данные → scripts/restore-backup.sh <папка> → сверяем
import gzip, json, pathlib, subprocess, tempfile
bk = pathlib.Path(tempfile.mkdtemp())
tables = sql("select string_agg(tablename, ',' order by tablename) from pg_tables where schemaname = 'public'").split(",")
for t in tables:
    data = sql(f'select coalesce(json_agg(x), \'[]\'::json)::text from (select * from public."{t}" order by 1) x')
    (bk / f"public.{t}.json.gz").write_bytes(gzip.compress(data.encode()))
(bk / "manifest.json").write_text(json.dumps({"day": "test", "tables": {t: 0 for t in tables}}))
before_b = sql("select count(*) || '|' || coalesce(max(id), 0) from baths")
sql("delete from player_aliases"); sql("update baths set name = name || ' (испорчено)' where id = 1")
r = subprocess.run(["scripts/restore-backup.sh", str(bk)], capture_output=True, text=True, cwd=pathlib.Path(__file__).resolve().parent.parent)
check("восстановление из копии проходит", r.returncode == 0, r.stderr[-400:])
check("данные вернулись как были", sql("select count(*) || '|' || coalesce(max(id), 0) from baths") == before_b
      and "испорчено" not in sql("select name from baths where id = 1") and int(sql("select count(*) from player_aliases")) >= 3)
nb = sql("insert into baths (name, status) values ('Проверка счётчика', 'pending') returning id").splitlines()[0]
check("счётчик id после восстановления продолжает с максимума", int(nb) > int(before_b.split("|")[1]))
sql(f"delete from baths where id = {nb}")

print("Точки бань")
sql("update baths set precision='region' where id in (10, 11, 12)")
put = lambda bath, inp: req("POST", "/functions/v1/bath-location", {"bath_id": bath, "input": inp}, token=shurik)
check("координаты текстом", put(10, "55.7558, 37.6173") == (200, {"lat": 55.7558, "lng": 37.6173}))
check("ссылка Яндекс Карт", put(11, "https://yandex.ru/maps/?ll=37.6176%2C55.7558&z=16&pt=37.6176,55.7558")[1] == {"lat": 55.7558, "lng": 37.6176})
check("ссылка Google Maps", put(12, "https://www.google.com/maps/place/X/@55.76,37.62,17z/data=!3d55.7640555!4d37.6245285")[1] == {"lat": 55.7640555, "lng": 37.6245285})
# точная уже стоит — участник не перезаписывает, а предлагает Комиссии (Рублевские стояли в Подольске, 14.10)
sql("delete from bath_point_requests where bath_id = 10")
s, r = put(10, "55.1111, 37.1111")
check("точную точку участник не перезаписывает — предлагает Комиссии", s == 202 and r.get("requested") and r.get("km", 0) > 50, (s, r))
check("точка бани прежняя, запрос ждёт Комиссию",
      sql("select round(lat::numeric, 4) from baths where id = 10") == "55.7558"
      and sql("select status || ' ' || source || ' ' || round(old_lat::numeric, 4) from bath_point_requests where bath_id = 10") == "pending site 55.7558")
s, r = put(10, "55.1112, 37.1112")
check("передумал — Комиссия решает по последней точке, прежний запрос снят",
      s == 202 and sql("select count(*) || ' ' || round(max(lat)::numeric, 4) from bath_point_requests where bath_id = 10") == "1 55.1112", (s, r))
s, r = put(10, "55.7560, 37.6174")
check("та же точка (до 100 м) — нового запроса нет", s == 200 and r.get("same") and sql("select count(*) from bath_point_requests where bath_id = 10") == "1", (s, r))
check("Комиссия переносит точную точку сама", req("POST", "/functions/v1/bath-location", {"bath_id": 10, "input": "55.7600, 37.6200"}, token=vitek)[0] == 200
      and sql("select round(lat::numeric, 4) from baths where id = 10") == "55.7600")
sql("delete from bath_point_requests where bath_id = 10")
check("без входа нельзя", req("POST", "/functions/v1/bath-location", {"bath_id": 10, "input": "55.7,37.6"})[0] == 401)
sql("update baths set country = null, region = null, precision = 'region' where id = 13")
# страну и регион функция спрашивает у геокодера OSM — на стенде это заглушка (tests/stub.py) с ответом настоящего Nominatim
put(13, "58.6036, 49.6601")   # Киров
check("страна и регион по точке — в написании таблицы (п. 14)", sql("select country || ' / ' || region from baths where id = 13") == "Россия / Кировская обл",
      sql("select country || ' / ' || region from baths where id = 13"))
# точная точка — регион по ней, даже если в таблице был другой (21.10: Хельсинки стояли в Хабаровском крае)
sql("update baths set country = 'Россия', region = 'Хабаровский край', precision = 'region' where id = 13")
put(13, "58.6036, 49.6601")
check("точная точка: регион по ней, а не из таблицы", sql("select country || ' / ' || region || ' / ' || (place_lat = lat) from baths where id = 13") == "Россия / Кировская обл / true",
      sql("select country || ' / ' || region from baths where id = 13"))
# точку передвинули мимо функции (Сверка, Радар, решение по запросу точки) — баня в очереди геокодера, он и правит регион
sql("update baths set lat = 55.7558, lng = 37.6176, precision = 'exact' where id = 13")
check("точку передвинули в базе — баня в очереди ebl-fill-places", sql("select count(*) from bath_place_due where id = 13") == "1")
req("GET", "/functions/v1/tg-bot?fillplaces=1&id=13")
check("очередь: регион по новой точке, баня из очереди ушла",
      sql("select region from baths where id = 13") == "Москва" and sql("select count(*) from bath_place_due where id = 13") == "0", sql("select region from baths where id = 13"))
# Комиссия поправила регион руками (карточка «Регион не тот?») и отметила точку — геокодер его не перепишет
sql("update baths set region = 'Московская обл', place_lat = lat, place_lng = lng where id = 13")
check("регион, решённый Комиссией к этой точке, в очередь не попадает", sql("select count(*) from bath_place_due where id = 13") == "0")
place13 = lambda: sql("select country || ' / ' || region from baths where id = 13")
req("POST", "/functions/v1/bath-location", {"bath_id": 13, "input": "24.4539, 54.3773"}, token=vitek)
check("страна в написании лиги: «ОАЭ», а не «Объединённые Арабские Эмираты»", place13() == "ОАЭ / Абу-Даби", place13())
req("POST", "/functions/v1/bath-location", {"bath_id": 13, "input": "36.8500, 31.0600"}, token=vitek)
check("Турция — провинция («Анталья»), не макрорегион", place13() == "Турция / Анталья", place13())
sql("update baths set lat = 58.6036, lng = 49.6601, country = 'Россия', region = 'Кировская обл', place_lat = 58.6036, place_lng = 49.6601 where id = 13")   # как после проверки выше
check("очередь видна только служебной роли", sql("select has_table_privilege('anon', 'public.bath_place_due', 'select') or has_table_privilege('authenticated', 'public.bath_place_due', 'select')") == "f")
# настоящий геокодер отвечает так же, как заглушка? Это проверка чужого сервиса по сети: сети нет или он ограничил частые
# запросы (429) — честно пропускаем с пометкой, а не валим весь набор
try:
    osm = urllib.request.urlopen(urllib.request.Request("https://nominatim.openstreetmap.org/reverse?format=jsonv2&lat=58.6036&lon=49.6601&zoom=5&accept-language=ru",
                                                        headers={"User-Agent": "ebl-tests"}), timeout=8)
    real = json.loads(osm.read()).get("address", {})
    check("[сеть] настоящий геокодер OSM отвечает как заглушка тестов: «Кировская область», «Россия»",
          (real.get("state"), real.get("country")) == ("Кировская область", "Россия"), real)
except (urllib.error.URLError, OSError, ValueError) as e:
    print(f"  – пропущено [сеть]: настоящий геокодер OSM сейчас недоступен ({getattr(e, 'code', None) or getattr(e, 'reason', None) or e})")
print("Фото с сайта")
# браузер получает места под фото и одноразовые ссылки, кладёт файлы прямо в бакет (здесь — заглушка), потом просит показать
ph = lambda what, body, token=None: req("POST", f"/functions/v1/photos?{what}", body, token=token)
one = {"visit_id": vid, "files": [{"w": 800, "h": 600}]}
check("без входа фото не добавить", ph("upload", one)[0] == 401)
check("вошедшему, но не участнику лиги — тоже", ph("upload", one, stranger)[0] == 401)
ov = sql(f"insert into visits (bath_id, entered_at, duration_min, created_by) values (5, now() - interval '3 days', 120, '{vit}') returning id").split()[0]
check("в чужой поход — нельзя", ph("upload", {**one, "visit_id": int(ov)}, shurik)[0] == 403)
sql(f"delete from visits where id = {ov}")
check("без размеров — нельзя", ph("upload", {**one, "files": [{"w": 0, "h": 600}]}, shurik)[0] == 400)
s, r = ph("upload", {"visit_id": vid, "files": [{"w": 1600, "h": 1200}, {"w": 1200, "h": 1600}]}, shurik)
check("участник похода получает места под фото и одноразовые ссылки на запись",
      s == 200 and len(r.get("photos", [])) == 2 and all("X-Amz-Signature=" in p["put"] and "X-Amz-Expires=900" in p["put_s"] for p in r["photos"]), (s, r))
check("пока файлы не легли — фото не видно", sql(f"select count(*) from visit_photos where visit_id = {vid} and ready") == "0")
p0, p1 = r["photos"]
for u in (p0["put"], p0["put_s"]):   # функции видят заглушку как host.docker.internal, тесты — как 127.0.0.1
    urllib.request.urlopen(urllib.request.Request(u.replace("host.docker.internal", "127.0.0.1"), data=b"\xff\xd8x\xff\xd9", method="PUT",
                                                  headers={"Content-Type": "image/jpeg", "Cache-Control": r["cache"]}))
check("чужое фото «готовым» не пометить", ph("done", {"ids": [p0["id"]]}, vitek)[1].get("ready") == [])
s, d = ph("done", {"ids": [p0["id"], p1["id"]]}, shurik)
check("показано только фото, у которого легли оба файла", s == 200 and d.get("ready") == [p0["id"]], (s, d))
check("и только оно видно участникам", sql(f"select string_agg(id::text, ',') from visit_photos where visit_id = {vid} and ready") == str(p0["id"]))
check("повтор ?done не отправляет в ОУД фото со старой страницы или без файлов",
      ph("done", {"ids": [p0["id"], p1["id"]], "oud": True}, shurik)[1].get("ready") == []
      and sql(f"select count(*) from visit_photos where visit_id = {vid} and oud_pending is not null") == "0")
sql(f"delete from visit_photos where visit_id = {vid}")

# убираем за собой: иначе следующий прогон упрётся в «одна баня в сутки»
sql(f"delete from visits where id = {vid}")
if season == 2026:
    sql("update settings set value = '40' where key = 'cutover_week'")
req("POST", "/functions/v1/recompute", {})

print("Радар — только Комиссии")
import subprocess, tempfile, pathlib
sql("delete from radar_places where key like 'test:%'")
places = [{"key": "test:1", "name": "Тестовые бани", "region": "Московская обл", "city": "Тестово", "lat": 55.9, "lng": 37.9, "kind": "public",
           "public_index": 92, "confidence": "high", "note": "Билет на сеанс, мужские и женские дни", "evidence": [{"quote": "Мужской день — суббота", "url": "https://example.org"}]}]
def push(pl):
    with tempfile.TemporaryDirectory() as d:
        f = pathlib.Path(d, "radar.json"); f.write_text(json.dumps(pl, ensure_ascii=False))
        out = subprocess.run(["python3", "scripts/radar/push.py", str(f)], capture_output=True, text=True, check=True).stdout
    r = subprocess.run(["docker", "exec", "-i", "supabase_db_ebl", "psql", "-U", "postgres", "-v", "ON_ERROR_STOP=1"], input=out, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
push(places)
rid = int(sql("select id from radar_places where key = 'test:1'"))
check("заливка прогона (scripts/radar/push.py) кладёт место в радар", sql(f"select kind || ' ' || public_index from radar_places where id = {rid}") == "public 92")
check("гость радар не видит", req("GET", "/rest/v1/radar_places?select=id")[0] in (401, 403))
check("участник радар не видит", req("GET", "/rest/v1/radar_places?select=id", token=shurik)[1] == [])
check("Комиссия радар видит", any(x["id"] == rid for x in req("GET", "/rest/v1/radar_places?select=id", token=vitek)[1]))
check("участник решать по радару не может", req("POST", "/rest/v1/rpc/radar_decide", {"p_id": rid, "p_action": "add"}, token=shurik)[0] >= 400)
s, bid = req("POST", "/rest/v1/rpc/radar_decide", {"p_id": rid, "p_action": "add"}, token=vitek)
check("Комиссия: «В лигу» — общественная баня с точной точкой", s == 200 and sql(f"select type || ',' || precision || ',' || status from baths where id = {bid}") == "public,exact,ok", (s, bid))
sql(f"update radar_places set address = 'пос. Тестово, 8а', map_url = 'https://2gis.ru/moscow/firm/70000001045082376', price_example = '900 ₽ — билет', gender_split = true where id = {rid}")
rf = req("POST", "/rest/v1/rpc/bath_facts", {"p_bath": bid})[1] or {}
check("заведённая из Радара баня — на карточке всё, что знает Радар: адрес, 2ГИС, цена, мужские и женские дни (30.10)",
      rf.get("address") == "пос. Тестово, 8а" and "2gis.ru" in (rf.get("twogis_url") or "") and rf.get("price") == "900 ₽ — билет"
      and "мужские" in (rf.get("gender_days") or "") and rf.get("source") == "radar", rf)
check("второе нажатие «В лигу» — та же баня, без дубля", req("POST", "/rest/v1/rpc/radar_decide", {"p_id": rid, "p_action": "add"}, token=vitek)[1] == bid)
places[0]["public_index"] = 95; push(places)
check("повторная заливка обновляет место, но решение Комиссии не трогает",
      sql(f"select public_index || ' ' || status || ' ' || bath_id from radar_places where id = {rid}") == f"95 added {bid}")
req("POST", "/rest/v1/rpc/radar_decide", {"p_id": rid, "p_action": "hide", "p_reason": "rental"}, token=vitek)
check("«Скрыть» с причиной и «вернуть»", sql(f"select status || ' ' || hide_reason from radar_places where id = {rid}") == "hidden rental"
      and req("POST", "/rest/v1/rpc/radar_decide", {"p_id": rid, "p_action": "reopen"}, token=vitek)[0] == 200 and sql(f"select status from radar_places where id = {rid}") == "new")
places2 = [{"key": "test:2", "name": "Тестовые термы", "region": "Москва", "lat": 55.7, "lng": 37.5, "kind": "spa", "public_index": 20}]
push(places2)
rid2 = int(sql("select id from radar_places where key = 'test:2'"))
s, bid3 = req("POST", "/rest/v1/rpc/radar_decide", {"p_id": rid2, "p_action": "add", "p_type": "spa"}, token=vitek)
check("«Завести» с выбранным типом — хуитнес", s == 200 and sql(f"select type from baths where id = {bid3}") == "spa", (s, bid3))
check("неизвестный тип не проходит", req("POST", "/rest/v1/rpc/radar_decide", {"p_id": rid2, "p_action": "add", "p_type": "дача"}, token=vitek)[0] >= 400
      or sql(f"select bath_id from radar_places where id = {rid2}") == str(bid3))
# 05.11: Радар на карте всем — места 70+, где лига не была; участник отмечает поход — место становится баней
push([{"key": "test:3", "name": "Тестовая баня на карте", "region": "Москва", "lat": 55.61, "lng": 37.41, "kind": "public", "public_index": 85, "note": "Билет на сеанс"},
      {"key": "test:4", "name": "Тестовая баня под вопросом", "region": "Москва", "lat": 55.62, "lng": 37.42, "kind": "public", "public_index": 60},
      {"key": "test:5", "name": "Тестовая баня с низким индексом", "region": "Москва", "lat": 55.63, "lng": 37.43, "kind": "public", "public_index": 40}])
rid3, rid4, rid5 = (int(sql(f"select id from radar_places where key = '{k}'")) for k in ("test:3", "test:4", "test:5"))
s, rp = req("POST", "/rest/v1/rpc/radar_public", {})
ids = [x[0] for x in (rp or {}).get("places", [])]
check("Радар на карте — гостю: места 50+, где лига не была (и «под вопросом» 50–69); ниже 50 нет; без цитат агентов",
      s == 200 and rid3 in ids and rid4 in ids and rid5 not in ids and len(rp["places"][ids.index(rid3)]) == 14 and "Мужской день" not in json.dumps(rp, ensure_ascii=False), (s, ids[:5]))
check("гость место в баню не превращает", req("POST", "/rest/v1/rpc/radar_to_bath", {"p_id": rid3})[0] >= 400)
check("ниже 50 в баню не превращается", req("POST", "/rest/v1/rpc/radar_to_bath", {"p_id": rid5}, token=shurik)[0] >= 400)
s, nb = req("POST", "/rest/v1/rpc/radar_to_bath", {"p_id": rid3}, token=shurik)
check("участник отмечает поход — место стало общественной баней с точной точкой", s == 200 and sql(f"select type || ',' || precision || ',' || status from baths where id = {nb}") == "public,exact,ok", (s, nb))
check("…второй раз — та же баня", req("POST", "/rest/v1/rpc/radar_to_bath", {"p_id": rid3}, token=shurik)[1] == nb)
rp = req("POST", "/rest/v1/rpc/radar_public", {})[1]
check("…на карте кольцом её больше нет, а индекс — у бани лиги", rid3 not in [x[0] for x in rp["places"]] and rp["index"].get(str(nb)) == 85, rp["index"].get(str(nb)))
sql("delete from radar_places where key like 'test:%'"); sql(f"delete from baths where id in ({bid}, {bid3}, {nb})")

print("Сверка каталога — только Комиссии")
sql("delete from catalog_proposals where run = 'test-run'")
b1 = int(sql("insert into baths (name, type, lat, lng, precision, status, country, region) values ('Тестовые бани сверки', 'public', 55.0, 37.0, 'city', 'ok', 'Россия', 'Москва') returning id").splitlines()[0])
b2 = int(sql("insert into baths (name, type, lat, lng, precision, status, country, region) values ('Тестовые бани сверки 2', 'public', 55.5, 37.5, 'exact', 'ok', 'Россия', 'Москва') returning id").splitlines()[0])
found = [{"id": b1, "found_name": "Тестовые бани", "address": "ул. Пара, 1", "lat": 55.01, "lng": 37.01, "point_src": "2gis", "match": 93, "match_final": 95,
          "bin": "new", "status": "open", "is_public": True, "price": "1000 ₽", "sections": ["общее"], "amenities": ["купель"],
          "evidence": [{"quote": "Мужской день — суббота", "url": "https://example.org"}]},
         {"id": b2, "found_name": "Тестовые бани 2", "lat": 55.5005, "lng": 37.5005, "point_src": "osm", "match": 92, "bin": "confirm", "status": "open"},
         {"id": 999999999, "found_name": "Удалённая баня", "match": 90}]
def push_cat(rows):
    with tempfile.TemporaryDirectory() as d:
        run = pathlib.Path(d, "test-run"); run.mkdir(); (run / "catalog.json").write_text(json.dumps(rows, ensure_ascii=False))
        out = subprocess.run(["python3", "scripts/catalog/push.py", str(run)], capture_output=True, text=True, check=True).stdout
    r = subprocess.run(["docker", "exec", "-i", "supabase_db_ebl", "psql", "-U", "postgres", "-v", "ON_ERROR_STOP=1"], input=out, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
push_cat(found)
p1, p2 = (int(sql(f"select id from catalog_proposals where run = 'test-run' and bath_id = {b}")) for b in (b1, b2))
check("заливка прогона (scripts/catalog/push.py) кладёт предложения; удалённую баню пропускает",
      sql("select count(*) from catalog_proposals where run = 'test-run'") == "2" and sql(f"select match || ' ' || place_status || ' ' || (evidence->0->>'quote') from catalog_proposals where id = {p1}") == "95 open Мужской день — суббота")
check("гость сверку не видит", req("GET", "/rest/v1/catalog_proposals?select=id")[0] in (401, 403))
check("участник сверку не видит", req("GET", "/rest/v1/catalog_proposals?select=id", token=shurik)[1] == [])
check("Комиссия сверку видит", {x["id"] for x in req("GET", "/rest/v1/catalog_proposals?select=id&run=eq.test-run", token=vitek)[1]} == {p1, p2})
check("участник решать по сверке не может", req("POST", "/rest/v1/rpc/catalog_decide", {"p_ids": [p1], "p_action": "accept"}, token=shurik)[0] >= 400
      and sql(f"select status from catalog_proposals where id = {p1}") == "new")
s, n = req("POST", "/rest/v1/rpc/catalog_decide", {"p_ids": [p1, p2], "p_action": "accept"}, token=vitek)
check("«Принять» пачкой: примерная точка становится найденной точной, нашу точную рядом не двигаем",
      s == 200 and n == 2 and sql(f"select lat || ' ' || lng || ' ' || precision from baths where id = {b1}") == "55.01 37.01 exact"
      and sql(f"select lat || ' ' || precision from baths where id = {b2}") == "55.5 exact", (s, n))
check("повторное «Принять» по решённому ничего не делает", req("POST", "/rest/v1/rpc/catalog_decide", {"p_ids": [p1, p2], "p_action": "accept"}, token=vitek)[1] == 0)
found[0]["price"] = "1200 ₽"; push_cat(found)
check("повторная заливка обновляет данные, но решение Комиссии не трогает",
      sql(f"select price || ' ' || status from catalog_proposals where id = {p1}") == "1200 ₽ accepted")
req("POST", "/rest/v1/rpc/catalog_decide", {"p_ids": [p1], "p_action": "reopen"}, token=vitek)
check("«Вернуть» после «Принять» — прежняя точка и точность", sql(f"select lat || ' ' || precision from baths where id = {b1}") == "55 city"
      and sql(f"select status from catalog_proposals where id = {p1}") == "new")
req("POST", "/rest/v1/rpc/catalog_decide", {"p_ids": [p1], "p_action": "reject", "p_reason": "closed"}, token=vitek)
req("POST", "/rest/v1/rpc/catalog_decide", {"p_ids": [p2], "p_action": "reopen"}, token=vitek)
req("POST", "/rest/v1/rpc/catalog_decide", {"p_ids": [p2], "p_action": "keep"}, token=vitek)
check("«Отклонить» с причиной и «Оставить нашу точку» — точки не трогают",
      sql(f"select status || ' ' || reject_reason from catalog_proposals where id = {p1}") == "rejected closed"
      and sql(f"select status from catalog_proposals where id = {p2}") == "kept" and sql(f"select lat || ' ' || precision from baths where id = {b1}") == "55 city")
check("неизвестное действие не проходит", req("POST", "/rest/v1/rpc/catalog_decide", {"p_ids": [p1], "p_action": "delete"}, token=vitek)[0] >= 400)
check("«О бане» всем: гостю — принятое (данные и ссылки), без заметок агентов и цитат",
      (lambda f: f and f.get("address") is None and f.get("run") == "test-run" and "note" not in f and "evidence" not in f)(req("POST", "/rest/v1/rpc/bath_facts", {"p_bath": b2})[1]))
check("непринятое и отклонённое гостю не видно", req("POST", "/rest/v1/rpc/bath_facts", {"p_bath": b1})[1] is None)
# обратный ход (20.10): у нас хуитнес, по факту — общественная; «Сделать общественной» и «Вернуть»
b3 = int(sql("insert into baths (name, type, lat, lng, precision, status, country, region) values ('Тестовый хуитнес сверки', 'spa', 55.2, 37.2, 'city', 'ok', 'Россия', 'Москва') returning id").splitlines()[0])
push_cat([{"id": b3, "found_name": "Тестовые бани", "lat": 55.21, "lng": 37.21, "point_src": "2gis", "match": 92, "bin": "new", "status": "open",
           "kind_found": "public", "kind_why": "билет 800 ₽ на человека, общее мужское отделение"}])
p3 = int(sql(f"select id from catalog_proposals where run = 'test-run' and bath_id = {b3}"))
check("заливка кладёт тип по факту и почему", sql(f"select kind_found || ' | ' || kind_why from catalog_proposals where id = {p3}") == "public | билет 800 ₽ на человека, общее мужское отделение")
s, n = req("POST", "/rest/v1/rpc/catalog_decide", {"p_ids": [p3], "p_action": "retype"}, token=vitek)
check("«Сделать общественной» — тип бани общественная, точка найденная точная", s == 200 and n == 1
      and sql(f"select type || ' ' || lat || ' ' || precision from baths where id = {b3}") == "public 55.21 exact", (s, n))
req("POST", "/rest/v1/rpc/catalog_decide", {"p_ids": [p3], "p_action": "reopen"}, token=vitek)
check("«Вернуть» после «Сделать общественной» — прежние тип и точка", sql(f"select type || ' ' || lat || ' ' || precision from baths where id = {b3}") == "spa 55.2 city")
sql(f"update baths set type = 'private' where id = {b2}")
check("у частной бани данные агентов всем не показываем (может быть чьей-то дачей)", req("POST", "/rest/v1/rpc/bath_facts", {"p_bath": b2})[1] is None)
sql(f"delete from baths where id = {b3}")
sql(f"delete from baths where id in ({b1}, {b2})")
check("баню удалили — её предложения уходят вместе с ней", sql("select count(*) from catalog_proposals where run = 'test-run'") == "0")

print("Закрытая баня")
bc = int(sql("insert into baths (name, type, lat, lng, precision, status, country, region) values ('Тестовая закрытая баня', 'public', 55.1, 37.1, 'exact', 'ok', 'Россия', 'Москва') returning id").splitlines()[0])
req("PATCH", f"/rest/v1/baths?id=eq.{bc}", {"closed_on": "2026-09-01"}, token=shurik)
check("участник баню закрытой не отметит", sql(f"select coalesce(closed_on::text, '') from baths where id = {bc}") == "")
s, _ = req("PATCH", f"/rest/v1/baths?id=eq.{bc}", {"closed_on": "2026-09-01"}, token=vitek)
check("Комиссия отмечает «закрыта» месяцем — баня остаётся в лиге, в общих данных с датой",
      s in (200, 204) and any(b["id"] == bc and b["closed_on"] == "2026-09-01" for b in req("POST", "/rest/v1/rpc/baths_all", {})[1]), s)
sql(f"delete from baths where id = {bc}")

print("Вход из мини-приложения Telegram")
from local import webapp_init
s, r = req("POST", "/functions/v1/tg-login?webapp=1", {"initData": webapp_init(2002, "Shurik_TG")})
check("подписанные Telegram данные мини-приложения — вход без кодов", s == 200 and r.get("token_hash") and r.get("nick") == "Шурик", (s, r))
bad = webapp_init(2002, "Shurik_TG").replace("Shurik_TG", "Vitek_TG")
check("подделанные данные (чужой username) — не пускаем", req("POST", "/functions/v1/tg-login?webapp=1", {"initData": bad})[0] == 401)
check("старые данные (двое суток) — не пускаем", req("POST", "/functions/v1/tg-login?webapp=1", {"initData": webapp_init(2002, "Shurik_TG", age=2 * 86400)})[0] == 401)

print("Рейтинг бани — восемь пунктов, оценивает тот, кто был")
# 01.11: печь, пар, аквазона, выход на улицу, кухня, атмосфера, сервис, цены — по 1–5, общая — среднее; с rating_since
rb = sql("insert into baths (name, status, type) values ('Тест-Рейтинг', 'ok', 'public') returning id").splitlines()[0]
def rvisit(when, status="ok", who=("Шурик",)):
    v = sql(f"insert into visits (bath_id, entered_at, duration_min, status, created_by) select {rb}, '{when}', 120, 'pending', id from players where nick = '{who[0]}' returning id").splitlines()[0]
    for n in who: sql(f"insert into visit_players (visit_id, player_id) select {v}, id from players where nick = '{n}'")
    if status == "ok": sql(f"update visits set status = 'ok' where id = {v}")
    return v
rv1 = rvisit("2026-11-01T18:00:00+03", who=("Шурик", "Витёк"))
check("«засчитано» — каждому из компании в очередь «оцени баню»",
      sql(f"select count(*) from rating_asks where visit_id = {rv1} and not done and stage = 0") == "2")
tok = sql(f"select token from rating_asks where visit_id = {rv1} and player_id = (select id from players where nick = 'Шурик')")
s, r = req("POST", "/functions/v1/tg-login?rate=1", {"token": tok})
check("личная ссылка на оценку: ключ приглашения — вход под тем, кого пригласили, и номер похода",
      s == 200 and r.get("token_hash") and r.get("nick") == "Шурик" and r.get("visit") == int(rv1), (s, r))
check("ключ не того вида — 400", req("POST", "/functions/v1/tg-login?rate=1", {"token": "abc"})[0] == 400)
check("чужой (несуществующий) ключ — 401", req("POST", "/functions/v1/tg-login?rate=1", {"token": "0" * 64})[0] == 401)
sql(f"update rating_asks set created_at = now() - interval '8 days' where token = '{tok}'")
check("ключ старше 7 дней — 401", req("POST", "/functions/v1/tg-login?rate=1", {"token": tok})[0] == 401)
sql(f"update rating_asks set created_at = now() where token = '{tok}'")
S = lambda **k: {**{c: 4 for c in ("stove", "steam", "aqua", "outdoor", "kitchen", "atmosphere", "service", "prices")}, **k}
check("гость оценить не может", req("POST", "/rest/v1/rpc/rate_visit", {"p_visit": rv1, "p_scores": S()})[0] >= 400)
check("не все восемь пунктов — не принимается",
      req("POST", "/rest/v1/rpc/rate_visit", {"p_visit": rv1, "p_scores": {"stove": 5}}, token=shurik)[0] >= 400)
check("оценка вне 1–5 — не принимается", req("POST", "/rest/v1/rpc/rate_visit", {"p_visit": rv1, "p_scores": S(steam=6)}, token=shurik)[0] >= 400)
s, ov = req("POST", "/rest/v1/rpc/rate_visit", {"p_visit": rv1, "p_scores": S(stove=5, steam=5, prices=2)}, token=shurik)
check("участник похода оценивает: общая — среднее восьми", s == 200 and float(ov) == 4.0, (s, ov))
check("…и из очереди «оцени» его убрали", sql(f"select done from rating_asks where visit_id = {rv1} and player_id = (select id from players where nick = 'Шурик')") == "t")
rv2 = rvisit("2026-11-01T20:00:00+03", who=("Витёк",))
check("чужой поход не оценить", req("POST", "/rest/v1/rpc/rate_visit", {"p_visit": rv2, "p_scores": S()}, token=shurik)[0] >= 400)
rv3 = rvisit("2026-10-20T18:00:00+03")
check("поход раньше рейтинга (до 01.11) не оценивается и в очередь не встаёт",
      req("POST", "/rest/v1/rpc/rate_visit", {"p_visit": rv3, "p_scores": S()}, token=shurik)[0] >= 400 and sql(f"select count(*) from rating_asks where visit_id = {rv3}") == "0")
# 08.11: поход на проверке оценить можно сразу — но до «засчитано» оценку и отзыв видит только автор
rv4 = rvisit("2026-11-01T21:00:00+03", status="pending")
check("поход на проверке — в очереди «оцени баню» сразу", sql(f"select count(*) from rating_asks where visit_id = {rv4}") == "1")
f4 = req("POST", "/rest/v1/rpc/rating_form", {"p_visit": rv4}, token=shurik)[1]
check("поход на проверке — форма открыта, с пометкой «после проверки»", f4 and f4["allowed"] and f4["held"], f4)
s4, o4 = req("POST", "/rest/v1/rpc/rate_visit", {"p_visit": rv4, "p_scores": S(stove=1, steam=1)}, token=shurik)
held_rows = lambda tok=None: len(req("GET", f"/rest/v1/bath_ratings?select=id&visit_id=eq.{rv4}", token=tok)[1] or [])
check("…оценка принята; гостю и другим не видна, автору — видна; в рейтинг бани не идёт",
      s4 == 200 and held_rows() == 0 and held_rows(vitek) == 0 and held_rows(shurik) == 1
      and (req("POST", "/rest/v1/rpc/bath_rating_all", {})[1].get(str(rb)) or {}).get("n") == 1, (s4, o4))
sql(f"insert into reviews (bath_id, player_id, rating, text, visit_id) values ({rb}, (select id from players where nick = 'Шурик'), 2, 'Отзыв на проверке', {rv4})")
held_rv = lambda tok=None: "Отзыв на проверке" in json.dumps(req("GET", f"/rest/v1/reviews?select=text&bath_id=eq.{rb}", token=tok)[1], ensure_ascii=False)
check("…отзыв к походу на проверке: гостю не виден (и в boot_public), автору — виден",
      not held_rv() and held_rv(shurik) and "Отзыв на проверке" not in json.dumps(req("POST", "/rest/v1/rpc/boot_public", {})[1].get("reviews"), ensure_ascii=False))
sql(f"update visits set status = 'ok' where id = {rv4}")
check("…засчитали — оценка и отзыв видны всем, в рейтинге бани две оценки", held_rows() == 1 and held_rv()
      and (req("POST", "/rest/v1/rpc/bath_rating_all", {})[1].get(str(rb)) or {}).get("n") == 2)
sql(f"update visits set status = 'rejected' where id = {rv4}")
check("…отклонили — оценка, отзыв и просьба оценить удалены; отклонённый поход не оценить",
      sql(f"select count(*) from bath_ratings where visit_id = {rv4}") == "0" and sql(f"select count(*) from reviews where visit_id = {rv4}") == "0"
      and sql(f"select count(*) from rating_asks where visit_id = {rv4}") == "0"
      and req("POST", "/rest/v1/rpc/rate_visit", {"p_visit": rv4, "p_scores": S()}, token=shurik)[0] >= 400
      and req("POST", "/rest/v1/rpc/rating_form", {"p_visit": rv4}, token=shurik)[1]["why"] == "rejected")
req("POST", "/rest/v1/rpc/rate_visit", {"p_visit": rv2, "p_scores": S(stove=2)}, token=vitek)
rv5 = rvisit("2026-11-02T18:00:00+03")
req("POST", "/rest/v1/rpc/rate_visit", {"p_visit": rv5, "p_scores": S(stove=3, steam=3, prices=3)}, token=shurik)
ra = req("POST", "/rest/v1/rpc/bath_rating_all", {})[1].get(str(rb)) or {}
check("рейтинг бани — по всем оценкам (каждый поход — своя): Шурик 4.0 и 3.63, Витёк 3.75 → 3.79, три оценки, печь 3.3",
      ra.get("n") == 3 and abs(float(ra["overall"]) - 3.79) < 0.01 and abs(float(ra["stove"]) - 3.3) < 0.01, ra)
f1 = req("POST", "/rest/v1/rpc/rating_form", {"p_visit": rv1}, token=shurik)[1]
check("форма показывает прежнюю оценку похода — можно поправить", f1["allowed"] and f1["scores"]["stove"] == 5, f1)
check("гостю рейтинг виден", str(rb) in (req("POST", "/rest/v1/rpc/bath_rating_all", {})[1] or {}))
# 01.11: оценка из карточки бани — по бане, где был (поход из таблицы — только год)
sql(f"insert into legacy_visits (bath_id, year, nick, n) values ({rb}, 2024, 'Витёк', 1)")
fb = req("POST", "/rest/v1/rpc/rating_form_bath", {"p_bath": rb}, token=vitek)[1]
check("оценка из карточки: был по таблице — можно, последний раз — дата похода портала, иначе год", fb["allowed"] and fb["year"] == 2026 and fb["entered_at"], fb)
rb2 = sql("insert into baths (name, status, type) values ('Тест-Рейтинг-2', 'ok', 'public') returning id").splitlines()[0]
sql(f"insert into legacy_visits (bath_id, year, nick, n) values ({rb2}, 2024, 'Витёк', 1)")
fb2 = req("POST", "/rest/v1/rpc/rating_form_bath", {"p_bath": rb2}, token=vitek)[1]
check("…баня только из таблицы — точной даты нет, год 2024", fb2["allowed"] and fb2["year"] == 2024 and fb2["entered_at"] is None, fb2)
check("…кто не был — нельзя", req("POST", "/rest/v1/rpc/rate_bath", {"p_bath": rb2, "p_scores": S()}, token=shurik)[0] >= 400)
s2, o2 = req("POST", "/rest/v1/rpc/rate_bath", {"p_bath": rb2, "p_scores": S(stove=5)}, token=vitek)
check("…был — оценил баню без похода на портале (4.13), в «моих оценённых» она есть",
      s2 == 200 and abs(float(o2) - 4.13) < 0.01 and int(rb2) in req("POST", "/rest/v1/rpc/my_rated_baths", {}, token=vitek)[1], (s2, o2))
req("POST", "/rest/v1/rpc/rate_bath", {"p_bath": rb2, "p_scores": S(stove=1)}, token=vitek)
check("…повторная оценка правит прежнюю, а не плодит", sql(f"select count(*) || ' ' || max(stove) from bath_ratings where bath_id = {rb2}") == "1 1")
sql(f"delete from baths where id = {rb2}")
sql(f"delete from visits where bath_id = {rb}"); sql(f"delete from baths where id = {rb}")

print("Кубок: очки тура отдельным зачётом, долгая — после ответа участника")
# туры и срок подтверждения долгой — вокруг «сейчас», чтобы проверка не зависела от даты прогона
ROUNDS = sql("select json_agg(r) from cup_rounds r")
sql("update cup_rounds set starts_at = now() - interval '3 days', ends_at = now() - interval '1 day' where n = 1")
sql("update cup_rounds set starts_at = now() - interval '1 day', ends_at = now() + interval '1 day' where n = 2")
sql("""insert into settings (key, value) select 'long_confirm', json_build_object('from', now() - interval '10 days', 'to', now() + interval '10 days')::jsonb
       on conflict (key) do update set value = excluded.value""")
def cteam(rnd, num, nicks):
    t = sql(f"insert into cup_teams (round, num) values ({rnd}, {num}) returning id").splitlines()[0]
    for n in nicks: sql(f"insert into cup_team_players (team_id, player_id) select {t}, id from players where nick = '{n}'")
    return int(t)
ta, tb, tc = cteam(1, 91, ("Шурик", "Витёк", "Леха")), cteam(1, 92, ("Ден", "Арс")), cteam(2, 93, ("Шурик",))
cb3 = sql("insert into baths (name, status, type) values ('Тест-Кубок-3', 'ok', 'public') returning id").splitlines()[0]
cb1 = sql("insert into baths (name, status, type) values ('Тест-Кубок-1', 'ok', 'public') returning id").splitlines()[0]
cb2 = sql("insert into baths (name, status, type) values ('Тест-Кубок-2', 'ok', 'spa') returning id").splitlines()[0]
def cvisit(bath, ago, who, dur=120):
    v = sql(f"""insert into visits (bath_id, entered_at, posted_at, duration_min, status, created_by)
                select {bath}, now() - interval '{ago}', now() - interval '{ago}', {dur}, 'pending', id from players where nick = '{who[0]}' returning id""").splitlines()[0]
    for n in who: sql(f"insert into visit_players (visit_id, player_id) select {v}, id from players where nick = '{n}'")
    sql(f"update visits set status = 'ok' where id = {v}")
    return int(v)
cv1 = cvisit(cb1, "2 days", ("Шурик", "Витёк"), dur=180)   # первый тур: двое из одной команды, долгая
cv2 = cvisit(cb2, "2 days", ("Шурик",))                     # хуитнес
cv3 = cvisit(cb1, "2 hours", ("Шурик",))                    # та же баня уже во втором туре
cv4 = cvisit(cb1, "2 days", ("Ден", "Фил"))                 # Фил в кубке не играет
cv5 = cvisit(cb3, "2 days", ("Леха", "Арс"))                # двое из разных команд: ни компании, ни встречи
cb4 = sql("insert into baths (name, status, type, cup_ok) values ('Тест-Кубок-Терма', 'ok', 'spa', true) returning id").splitlines()[0]
cv6 = cvisit(cb4, "2 days", ("Шурик",))                     # терма с отметкой Комиссии «в зачёт кубка»
s, r = req("POST", "/functions/v1/recompute", {})
check("пересчёт считает и кубок", s == 200 and r["ok"] and r["cup"]["ok"], r)
def cpts():
    return {(p["visit_id"], p["nick"]): p for p in req("GET", "/rest/v1/cup_points?select=visit_id,nick,round,team_id,total,lines", token=shurik)[1]}
keys = lambda p: sorted(l[0] for l in p["lines"])
c = cpts()
check("общественная в туре: поход, общественная, уникальная, ультра, встреча команды, компания как в чемпионате (в бане четверо — +1); долгая без подтверждения — нет",
      keys(c[(cv1, "Шурик")]) == ["company", "public", "team", "ultra", "unique", "visit"] and c[(cv1, "Шурик")]["total"] == 6
      and c[(cv1, "Витёк")]["total"] == 6 and c[(cv1, "Шурик")]["round"] == 1 and c[(cv1, "Шурик")]["team_id"] == ta, c)
check("хуитнес в кубке — ноль", c[(cv2, "Шурик")]["total"] == 0 and c[(cv2, "Шурик")]["lines"] == [], c.get((cv2, "Шурик")))
champ6 = [l[0] for p in req("GET", f"/rest/v1/visit_points?visit_id=eq.{cv6}&select=lines", token=shurik)[1] for l in p["lines"]]
check("терма с отметкой «в зачёт кубка» (п. 22) — в кубке как общественная: поход и общественная — 2 очка, плюс уникальная; в чемпионате она по-прежнему хуитнес",
      keys(c[(cv6, "Шурик")])[:1] == ["public"] and {"visit", "public", "unique"} <= set(keys(c[(cv6, "Шурик")])) and "public" not in champ6 and "visit" in champ6, (c.get((cv6, "Шурик")), champ6))
s1, r1 = req("PATCH", f"/rest/v1/baths?id=eq.{cb2}", {"cup_ok": True}, token=shurik, headers={"Prefer": "return=representation"})
check("отметку «в зачёт кубка» ставит только Комиссия; гостю она видна в справочнике бань",
      (s1 >= 400 or r1 == []) and sql(f"select cup_ok from baths where id = {cb2}") == "f"
      and any(b["id"] == int(cb4) and b["cup_ok"] is True for b in req("POST", "/rest/v1/rpc/baths_all", {})[1]))
check("следующий тур — по времени поста; уникальная считается с начала кубка, между турами не обнуляется",
      c[(cv3, "Шурик")]["round"] == 2 and c[(cv3, "Шурик")]["team_id"] == tc and keys(c[(cv3, "Шурик")]) == ["public", "visit"], c.get((cv3, "Шурик")))
check("один из команды — компания есть, встречи нет; кто в кубке не играет — без очков кубка, но в компанию считается; регионов и стран в кубке нет",
      keys(c[(cv4, "Ден")]) == ["company", "public", "ultra", "unique", "visit"] and (cv4, "Фил") not in c
      and not any(l[0] in ("region", "country") for p in c.values() for l in p["lines"]), c)
check("двое из разных команд — ни компании, ни встречи команды",
      all(keys(c[(cv5, n)]) == ["public", "ultra", "unique", "visit"] for n in ("Леха", "Арс")), [c.get((cv5, n)) for n in ("Леха", "Арс")])
champ = lambda: {p["nick"]: [l[0] for l in p["lines"]] for p in req("GET", f"/rest/v1/visit_points?visit_id=eq.{cv1}&select=nick,lines", token=shurik)[1]}
check("в чемпионате долгая тоже ждёт ответа участника", all("long" not in l and "visit" in l for l in champ().values()) and len(champ()) == 2, champ())
row = f"/rest/v1/visits?id=eq.{cv1}"
s1, r1 = req("PATCH", row, {"long_ok": True}, token=shurik, headers={"Prefer": "return=representation"})
s2, r2 = req("PATCH", row, {"long_ok": True}, token=vitek, headers={"Prefer": "return=representation"})
check("через сайт долгую не подтверждают ни участник, ни Комиссия",
      (s1 >= 400 or r1 == []) and s2 >= 400 and sql(f"select long_ok from visits where id = {cv1}") == "f", (s1, r1, s2, r2))
s, r = req("POST", "/rest/v1/visits", {"bath_id": int(cb1), "entered_at": "2026-11-23T12:00:00+03",
            "duration_min": 180, "created_by": vit, "long_ok": True}, token=vitek)
check("через сайт нельзя сразу создать поход с подтверждённой долгой", s >= 400 and "подтверждает бот" in str(r), (s, r))
sql(f"update visits set long_ok = true where id = {cv1}")
req("POST", "/functions/v1/recompute", {})
c = cpts()
check("подтвердили — долгая и в кубке, и в чемпионате", "long" in keys(c[(cv1, "Шурик")]) and c[(cv1, "Витёк")]["total"] == 7
      and all("long" in l for l in champ().values()), (c[(cv1, "Шурик")], champ()))
s, r = req("PATCH", row, {"long_ok": False}, token=vitek, headers={"Prefer": "return=representation"})
check("Комиссия может снять ошибочное подтверждение", s == 200 and r and r[0]["long_ok"] is False, (s, r))
sql("update settings set value = jsonb_set(value, '{to}', to_jsonb((select starts_at from cup_rounds where n = 2))) where key = 'long_confirm'")
sql(f"update visits set duration_min = 180 where id = {cv3}")
req("POST", "/functions/v1/recompute", {})
champ3 = sql(f"select lines @> '[[\"long\",1]]'::jsonb from visit_points where visit_id = {cv3} and nick = 'Шурик'")
check("в новом туре долгая на доверии в обоих зачётах, в прежнем ещё нужна отметка",
      champ3 == "t" and "long" in keys(cpts()[(cv3, "Шурик")]) and all("long" not in l for l in champ().values()))
sql("delete from settings where key = 'long_confirm'")
req("POST", "/functions/v1/recompute", {})
check("срока нет (кубок кончился) — долгая снова без подтверждения", all("long" in l for l in champ().values()), champ())
check("очки кубка по походам гостю закрыты", (req("GET", "/rest/v1/cup_points?select=nick")[1] or []) == [] or req("GET", "/rest/v1/cup_points?select=nick")[0] >= 400)
check("запись в кубок — только пересчётом", req("POST", "/rest/v1/rpc/cup_apply", {"p_points": []}, token=vitek)[0] >= 400
      and req("POST", "/rest/v1/cup_teams", {"round": 1, "num": 99}, token=vitek)[0] >= 400)
cup = req("POST", "/rest/v1/rpc/boot_public", {})[1].get("cup") or {}
me1 = [p for p in cup.get("points", []) if p["nick"] == "Шурик" and p["round"] == 1]
check("гостю в boot_public — туры, команды и суммы по турам (без походов)",
      len(cup.get("rounds", [])) == 5 and any(t["num"] == 91 and sorted(t["players"]) == ["Витёк", "Леха", "Шурик"] for t in cup.get("teams", []))
      and me1 and me1[0]["total"] == 7 + c[(cv6, "Шурик")]["total"] and me1[0]["baths"] == 2 and "visit_id" not in json.dumps(cup), cup)
sql(f"delete from visits where bath_id in ({cb1}, {cb2}, {cb3}, {cb4})"); sql(f"delete from baths where id in ({cb1}, {cb2}, {cb3}, {cb4})"); sql("delete from cup_teams")
sql(f"update cup_rounds r set starts_at = x.starts_at, ends_at = x.ends_at from json_populate_recordset(null::cup_rounds, '{ROUNDS}') x where x.n = r.n")
print("Кубок: итоги тура считает система, принимает Комиссия; жребий можно перетянуть")
rpc = lambda fn, body, token=None: req("POST", f"/rest/v1/rpc/{fn}", body, token=token)
CUP18 = [["Ден", "Арс", "Alex B"], ["Витёк", "Женёк В", "Миша П"], ["Денис", "Махмуд", "Даня"],
         ["Шурик", "Фил", "Данюс"], ["Леха", "Ахмед", "san4ony"], ["Диман", "Хвост", "Симба"]]
for i, nicks in enumerate(CUP18): cteam(1, i + 1, nicks)
sql("update cup_rounds set starts_at = now() - interval '1 day', ends_at = now() + interval '1 day' where n = 1")
s, r = rpc("cup_propose", {"p_round": 1}, vitek)
check("тур ещё идёт — итоги не подвести", s >= 400 and "не сыгран" in json.dumps(r, ensure_ascii=False), (s, r))
for n in range(1, 6):   # все пять туров уже сыграны, один за другим
    sql(f"update cup_rounds set starts_at = now() - interval '{12 - 2 * n} hours', ends_at = now() - interval '{10 - 2 * n} hours' where n = {n}")
tb3 = sql("insert into baths (name, status, type) values ('Тест-Кубок-3', 'ok', 'public') returning id").splitlines()[0]
# походы-носители очков, по одному на тур: очки кладём прямо в cup_points — так места известны заранее.
# Первый ждёт проверки и запощен в первом туре, остальные — задолго до кубка
tvs = [sql(f"""insert into visits (bath_id, entered_at, posted_at, duration_min, status, created_by)
               select {tb3}, now() - interval '{ago}', now() - interval '{ago}', 120, 'pending', id from players where nick = 'Шурик' returning id""").splitlines()[0]
       for ago in ("9 hours", "40 days", "41 days", "42 days", "43 days")]
def cup_teams_of(rnd):
    rows = json.loads(sql(f"""select coalesce(json_agg(json_build_object('id', t.id, 'num', t.num, 'path', t.path, 'players',
        (select json_agg(p.nick order by p.nick) from cup_team_players tp join players p on p.id = tp.player_id where tp.team_id = t.id)) order by t.path, t.num), '[]')
        from cup_teams t where t.round = {rnd}"""))
    return rows
def cup_score(rnd, totals=None):
    """Очки тура: команды по порядку (путь, номер) — по убыванию, внутри команды — тоже; totals — свои очки по нику."""
    sql(f"delete from cup_points where round = {rnd}")
    teams = cup_teams_of(rnd)
    for i, t in enumerate(teams):
        for j, nick in enumerate(t["players"]):
            total = (totals or {}).get(nick, 60 - 10 * i - j)
            sql(f"insert into cup_points (visit_id, nick, round, team_id, total) values ({tvs[rnd - 1]}, '{nick}', {rnd}, {t['id']}, {total})")
    return teams
fates = lambda pr, to: sorted(p["nick"] for t in pr["results"] for p in t["players"] if p["to"] == to)
sets = lambda pr, path: sorted(sorted(t["players"]) for t in pr["teams"] if t["path"] == path)
# тур 1: команды 1..6 по убыванию; в команде первый по списку — лучший
pts1 = {n: 60 - 10 * i - j for i, t in enumerate(CUP18) for j, n in enumerate(t)}
cup_score(1, pts1)
check("итоги подводит только Комиссия", rpc("cup_propose", {"p_round": 1}, shurik)[0] >= 400 and rpc("cup_propose", {"p_round": 1})[0] >= 400
      and rpc("cup_accept", {"p_round": 1}, shurik)[0] >= 400 and rpc("cup_build", {"p_round": 1}, vitek)[0] >= 400)
s, p1 = rpc("cup_propose", {"p_round": 1}, vitek)
T = CUP18
check("после тура 1: первая команда целиком, во второй и третьей — двое лучших плюс лучшие пятой и четвёртой",
      s == 200 and sets(p1, "champions") == sorted([sorted(T[0]), sorted(T[1][:2] + T[4][:1]), sorted(T[2][:2] + T[3][:1])]), (s, p1))
losers1 = sorted([T[1][2], T[2][2]] + T[3][1:] + T[4][1:] + T[5])
check("остальные девять — на путь ебланов, жребий развёл их в три команды по трое; заявка тура на проверке посчитана",
      p1["draw"] is True and len(sets(p1, "losers")) == 3 and sorted(n for t in sets(p1, "losers") for n in t) == losers1
      and all(len(t) == 3 for t in sets(p1, "losers")) and fates(p1, "losers") == losers1 and p1["pending"] == 1, p1)
check("повторно — то же предложение (его видит вся Комиссия)", rpc("cup_propose", {"p_round": 1}, vitek)[1]["teams"] == p1["teams"])
redraws = [rpc("cup_propose", {"p_round": 1, "p_redraw": True}, vitek)[1] for _ in range(6)]
check("не устроил жребий — новый: путь ебланов другой, путь чемпионов тот же",
      any(sets(x, "losers") != sets(p1, "losers") for x in redraws) and all(sets(x, "champions") == sets(p1, "champions") for x in redraws))
p1 = redraws[-1]
hist = lambda: (req("POST", "/rest/v1/rpc/boot_public", {})[1].get("cup") or {}).get("history")
check("пока Комиссия не приняла — команд следующего тура нет, предложение никому не видно",
      cup_teams_of(2) == [] and hist() == [] and (req("GET", "/rest/v1/cup_transitions?select=round", token=shurik)[0] >= 400
      or req("GET", "/rest/v1/cup_transitions?select=round", token=shurik)[1] == []))
sql(f"update cup_points set total = total + 1 where round = 1 and nick = '{T[0][0]}'")
s, r = rpc("cup_accept", {"p_round": 1}, vitek)
check("очки изменились после предложения — принять нельзя", s >= 400 and "изменились" in json.dumps(r, ensure_ascii=False) and cup_teams_of(2) == [], (s, r))
p1 = rpc("cup_propose", {"p_round": 1}, vitek)[1]
s, r = rpc("cup_accept", {"p_round": 1}, vitek)
t2 = cup_teams_of(2)
check("Комиссия приняла — команды тура 2 ровно как в предложении, итог в истории",
      s < 300 and sorted(sorted(t["players"]) for t in t2 if t["path"] == "losers") == sets(p1, "losers")
      and sorted(sorted(t["players"]) for t in t2 if t["path"] == "champions") == sets(p1, "champions")
      and [h["round"] for h in hist()] == [1] and "basis" not in json.dumps(hist()), (s, r, t2))
check("принятое не переподвести, через тур не перескочить",
      rpc("cup_propose", {"p_round": 1}, vitek)[0] >= 400 and rpc("cup_accept", {"p_round": 1}, vitek)[0] >= 400 and rpc("cup_propose", {"p_round": 3}, vitek)[0] >= 400)
check("отменить принятие — только Комиссия; команды тура 2 убраны", rpc("cup_reopen", {"p_round": 1}, shurik)[0] >= 400
      and rpc("cup_reopen", {"p_round": 1}, vitek)[0] < 300 and cup_teams_of(2) == [] and hist() == [])
check("и принять снова — те же команды", rpc("cup_accept", {"p_round": 1}, vitek)[0] < 300
      and sorted(sorted(t["players"]) for t in cup_teams_of(2)) == sorted(sorted(t["players"]) for t in t2))
# тур 2: на пути ебланов во второй команде двое набрали поровну — выбывает тот, кто ниже в чемпионате
t2 = cup_teams_of(2)
ch, lo = [t for t in t2 if t["path"] == "champions"], [t for t in t2 if t["path"] == "losers"]
tie = lo[1]["players"][1:]
teams2 = cup_score(2, {tie[0]: 15, tie[1]: 15, lo[1]["players"][0]: 19})
place = {n: int(x) for n, x in (row.split("|") for row in sql("select nick, row_number() over (order by total desc, baths desc, nick) from standings").splitlines())}
s, p2 = rpc("cup_propose", {"p_round": 2}, vitek)
out2 = fates(p2, "out")
worse = max(tie, key=lambda n: place.get(n, 99))
check("после тура 2, путь чемпионов: первая целиком, двое лучших второй и лучший третьей; трое выбывших — третья команда пути ебланов как есть",
      s == 200 and p2["draw"] is False and sets(p2, "champions") == sorted([sorted(ch[0]["players"]), sorted(ch[1]["players"][:2] + ch[2]["players"][:1])])
      and sorted(ch[1]["players"][2:] + ch[2]["players"][1:]) in sets(p2, "losers"), (s, p2))
check("путь ебланов: первая целиком, вторая теряет худшего и берёт лучшего третьей; трое покидают кубок",
      sorted(lo[0]["players"]) in sets(p2, "losers") and len(sets(p2, "losers")) == 3 and len(out2) == 3
      and sorted(lo[2]["players"][1:]) == sorted(n for n in out2 if n in lo[2]["players"]) and lo[2]["players"][0] in fates(p2, "losers"), p2)
check("поровну очков в команде — выбывает тот, кто ниже в чемпионате",
      len([n for n in tie if n in out2]) == 1 and (place.get(tie[0], 99) == place.get(tie[1], 99) or worse in out2), (tie, out2, place))
rpc("cup_accept", {"p_round": 2}, vitek)
t3 = cup_score(3)
check("тур 3: две команды на пути чемпионов и три на пути ебланов", [t["path"] for t in t3] == ["champions"] * 2 + ["losers"] * 3, t3)
s, p3 = rpc("cup_propose", {"p_round": 3}, vitek)
check("после тура 3: победитель пути чемпионов — в финал и отдыхает, проигравший — на путь ебланов; в туре 4 три команды пути ебланов",
      s == 200 and sorted(p3["rest"]) == sorted(t3[0]["players"]) == fates(p3, "final") and sets(p3, "champions") == []
      and len(sets(p3, "losers")) == 3 and sorted(t3[1]["players"]) in sets(p3, "losers") and len(fates(p3, "out")) == 3, (s, p3))
rpc("cup_accept", {"p_round": 3}, vitek)
t4 = cup_score(4)
s, p4 = rpc("cup_propose", {"p_round": 4}, vitek)
check("после тура 4: в финале — отдыхавшие чемпионы и лучшая команда пути ебланов, шестеро покидают кубок",
      s == 200 and len(t4) == 3 and sets(p4, "champions") == [sorted(p3["rest"])] and sets(p4, "losers") == [sorted(t4[0]["players"])]
      and len(fates(p4, "out")) == 6, (s, p4))
rpc("cup_accept", {"p_round": 4}, vitek)
t5 = cup_score(5)
s, p5 = rpc("cup_propose", {"p_round": 5}, vitek)
check("финал: победитель — кто набрал больше, следующего тура нет", s == 200 and p5["teams"] == [] and fates(p5, "winner") == sorted(t5[0]["players"])
      and fates(p5, "second") == sorted(t5[1]["players"]), (s, p5))
# жребий — последний аргумент (23.11): команды равны по очкам, сумме мест в чемпионате и баням — победителя тянет система
six = [n for t in t5 for n in t["players"]]
sql("delete from standings where nick in (" + ", ".join(f"'{n}'" for n in six) + ")")   # мест в чемпионате нет ни у кого — суммы равны; таблицу вернёт пересчёт в конце
cup_score(5, {n: 5 for n in six})
lots = [rpc("cup_propose", {"p_round": 5, "p_redraw": True}, vitek)[1] for _ in range(12)]
check("полное равенство команд — места разводит жребий, это помечено; без равенства пометки нет",
      p5.get("lot") is False and not any(t.get("lot") for t in p5["results"])
      and all(x.get("lot") is True and all(t.get("lot") for t in x["results"]) and all(pp.get("lot") for t in x["results"] for pp in t["players"]) for x in lots)
      and len({tuple(fates(x, "winner")) for x in lots}) == 2, [fates(x, "winner") for x in lots])
check("повторный просмотр жребий не перетягивает — предложение то же, и его можно принять",
      all(fates(rpc("cup_propose", {"p_round": 5}, vitek)[1], "winner") == fates(lots[-1], "winner") for _ in range(4)))
check("итоги финала приняты — в истории все пять туров", rpc("cup_accept", {"p_round": 5}, vitek)[0] < 300 and [h["round"] for h in hist()] == [1, 2, 3, 4, 5]
      and cup_teams_of(6) == [])
sql("delete from cup_transitions"); sql("delete from cup_teams"); sql(f"delete from visits where bath_id = {tb3}"); sql(f"delete from baths where id = {tb3}")
sql(f"update cup_rounds r set starts_at = x.starts_at, ends_at = x.ends_at from json_populate_recordset(null::cup_rounds, '{ROUNDS}') x where x.n = r.n")
req("POST", "/functions/v1/recompute", {})

print("Комментарии к походам: пишут и читают участники лиги, удаляет автор или Комиссия")
cv = sql("insert into visits (bath_id, entered_at, duration_min, status, created_by) select 22, '2026-11-01T18:00:00+03', 120, 'pending', id from players where nick = 'Шурик' returning id").splitlines()[0]
cm = lambda tok, who, text, **kw: req("POST", "/rest/v1/visit_comments", {"visit_id": int(cv), "player_id": player_id(who), "text": text, **kw}, token=tok)
cn = lambda: sql(f"select count(*) from visit_comments where visit_id = {cv}")
seen = lambda tok=None: req("GET", f"/rest/v1/visit_comments?select=text&visit_id=eq.{cv}", token=tok)
check("участник комментирует поход от себя", cm(shurik, "Шурик", "С лёгким паром!")[0] == 201 and cm(vitek, "Витёк", "И тебя")[0] == 201 and cn() == "2")
check("от чужого имени, пустой, длиннее 500 знаков и со своим временем — нельзя",
      cm(shurik, "Витёк", "подлог")[0] == 403 and cm(shurik, "Шурик", "   ")[0] >= 400 and cm(shurik, "Шурик", "я" * 501)[0] >= 400
      and cm(shurik, "Шурик", "вчера", created_at="2026-01-01T00:00:00+03")[0] >= 400 and cm(shurik, "Шурик", "я" * 500)[0] == 201 and cn() == "3")
check("участники лиги видят комментарии; гость и человек без ника — нет, и написать не могут",
      len(seen(shurik)[1]) == 3 and len(seen(vitek)[1]) == 3 and not (seen()[0] == 200 and seen()[1]) and seen(stranger)[1] == []
      and cm(stranger, "Леха", "я не в лиге")[0] >= 400 and cm(None, "Шурик", "гость")[0] >= 400 and cn() == "3")
check("править комментарий нельзя", req("PATCH", f"/rest/v1/visit_comments?visit_id=eq.{cv}", {"text": "правка"}, token=shurik)[0] >= 400
      and sql(f"select count(*) from visit_comments where visit_id = {cv} and text = 'правка'") == "0")
req("DELETE", f"/rest/v1/visit_comments?visit_id=eq.{cv}&text=eq.{urllib.parse.quote('И тебя')}", token=shurik)
check("чужой комментарий участник не удалит", cn() == "3")
req("DELETE", f"/rest/v1/visit_comments?visit_id=eq.{cv}&text=eq.{urllib.parse.quote('С лёгким паром!')}", token=shurik)
check("свой — удаляет", cn() == "2")
req("DELETE", f"/rest/v1/visit_comments?visit_id=eq.{cv}&player_id=eq.{player_id('Шурик')}", token=vitek)
check("Комиссия удаляет любой", cn() == "1")
sql(f"delete from visits where id = {cv}")
check("удалили поход — комментарии ушли с ним", cn() == "0")

# Репетиция полуночи в транзакции. Часы подменены только в этой копии функции до rollback.
rollover = sql("""
begin;
update settings set value='2026' where key='season';
update settings set value='40' where key='cutover_week';
delete from settings where key='cutover_2026';
do $$
begin
  execute replace(pg_get_functiondef('public.apply_seasons(int,jsonb,jsonb,jsonb)'::regprocedure),
    'clock_timestamp()', 'timestamptz ''2026-12-31 21:00:00+00'' ');
  insert into week_posts (season,week,chat_id,posted_at) values (2026,53,1,'2027-01-01 00:01+03')
    on conflict (season,week) do update set posted_at = excluded.posted_at;
  perform apply_seasons(2027, '[{"season":2026,"standings":[{"nick":"Леха","week_baths":{"53":1},"week_pts":{"53":15}}]}]', '[]', '[]');
  if exists (select from standings) then raise exception 'Январская таблица не пуста'; end if;
  perform apply_seasons(2027, '[{"season":2026,"standings":[{"nick":"Леха","week_baths":{"53":2},"week_pts":{"53":15}}]}]', '[]', '[]');
end $$;
select 'январь' where (boot_public()->>'season')::int = 2027
  and (select value from settings where key='cutover_week') = '1'::jsonb
  and (select value from settings where key='cutover_2026') = '40'::jsonb
  and exists (select from json_array_elements(boot_public()->'week_posts') w
              where w->>'season'='2026' and w->>'week'='53' and w->'rows'->0->>1='2' and w->>'chat_id' is null);
rollback;
""")
check("полночь по Москве — январь пустой, декабрь в архиве и ленте обновляется без дубля", "январь" in rollover, rollover)
print("Итоги недели в ленту: какие недели бот запостил — в boot_public, сама таблица закрыта")
sql(f"insert into week_posts (season, week, chat_id, posted_at) values ({season}, 3, 1, now()), ({season-1}, 4, 1, '{season-1}-02-01') on conflict do nothing")
wp = req("GET", "/rest/v1/rpc/boot_public")[1]["week_posts"]
check("в boot_public — недели этого сезона с временем поста, без чата и сообщения",
      [set(w) for w in wp if w["week"] == 3] == [{"week", "posted_at"}] and not [w for w in wp if w["week"] == 4], wp)
hidden = lambda tok=None: req("GET", "/rest/v1/week_posts?select=week", token=tok)
check("сама таблица week_posts гостю и участнику не видна", not (hidden()[0] == 200 and hidden()[1]) and not (hidden(shurik)[0] == 200 and hidden(shurik)[1]))
sql("delete from week_posts where chat_id = 1 and week in (3, 4)")
print("Готово.")
