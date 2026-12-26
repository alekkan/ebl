# Регламент работ

Всё выполняется из корня репозитория. Нужны: Supabase CLI (`supabase login`), `gh` под аккаунтом `alekkan`, Python 3, Docker (для локального стенда).
Боевой проект Supabase: `yeerkfdgmhcmvdqzaoio`. Привязка: `supabase link --project-ref yeerkfdgmhcmvdqzaoio`.

## Выложить изменения

Всё — только из актуального `main` после pull request (скрипты это проверяют) и только с зелёными тестами (`scripts/check.sh`,
нужен локальный стенд). Порядок работы целиком — ветки, PR, «выкладываю» в чат, откат — в [workflow.md](workflow.md).

| Что поменял | Команда |
|---|---|
| Сайт (`prototype/`) | `scripts/deploy.sh` — проверки, затем сборка во временной копии → хранилище Яндекса `ebl.su` и резерв `gh-pages` (в `main` не пишет; нужен `yc`) |
| Схему базы, edge-функции | `scripts/deploy-backend.sh [функция …]` — проверки, `supabase db push`, функции (без аргументов — изменённые с прошлой выкладки, `ALL=1` — все), пересчёт |
| Движок очков (`_shared/scoring.js`) | `scripts/deploy-backend.sh recompute` |
| `_shared/*` (geo, place, avatar, greetings) | `scripts/deploy-backend.sh` без аргументов — изменился `_shared`, выложатся все функции |
| И сайт, и бэкенд | `scripts/deploy-all.sh [функция …]` — проверки один раз, потом бэкенд, потом сайт |

Все функции деплоятся с `--no-verify-jwt`: Telegram и pg_cron не присылают ключ Supabase, проверка — внутри функций.

**Аватарки** (04.11): через шлюз фото шли из Supabase за Cloudflare по 1–8 с и с `no-cache` — в таблице секундами висели
буквы. `deploy.sh` перед заливкой зовёт `scripts/mirror_avatars.py`: качает фото всех участников (`players.photo_url`) в
`ava/<хэш адреса>.jpg` и пишет `data/ava.json` «адрес → копия»; хэш — от адреса с `?v=`, сменил фото — новая копия. Сайт
берёт копию, если она есть, иначе — через шлюз, как раньше. Не скачалось — выкладка идёт дальше без копий. В репозитории
`prototype/data/ava.json` — пустой `{}` (стенд и витрина).

**Грабли статики:**

- В Яндексе `index.html` заливается последним и с `Cache-Control: no-cache`, остальное — `max-age=600`. Старые файлы из хранилища
  `deploy.sh` не удаляет — если переименовал или убрал файл, удали его: `yc storage s3 rm s3://ebl.su/<путь>`.
- GitHub Pages кэширует файлы на 10 минут. `deploy.sh` проставляет `?v=<время>` к `style.css`, `app.js`, `db.js`, `config.js`
  в `index.html`, чтобы новая страница не смешалась со старым скриптом. Не убирать.
- Ветку `gh-pages` GitHub сам дописывает (коммитит `CNAME` при смене домена), поэтому `deploy.sh` перезаписывает её `--force`.
  Это только сборка — ничего ценного там нет.
- `prototype/CNAME` нужен только резерву на GitHub Pages: с ним GitHub Pages отдаёт сайт по ebl.su, если DNS вернуть на GitHub
  (откат — раздел «Домен ebl.su»). Основной сайт — в хранилище Яндекса, `CNAME` туда не заливается.

## Переход с таблицы на портал (сделан 26.09.2026, неделя W39)

До портала таблицу вёл Виктор из Комиссии. Портал считает с W39 (`cutover_week = 39`): итог и бани до W38 — из таблицы,
на W39 бани из таблицы (внесённые до выгрузки 26.09 в 20:14) и засчитанные на портале складываются, места за W39 и дальше
раздаёт портал. После выгрузки в таблицу ничего не вносим — только бот и сайт, иначе поход посчитается дважды.
Таблицу Виктора портал только читает (публичная выгрузка xlsx), ничего в неё не пишет.

Если Виктор дописал в таблицу походы, сделанные до выгрузки, — перевыгрузить можно, пока тех же походов нет на портале:

1. Сверить, что id бань не сдвинулись: id — номер строки в таблице; новая строка в середине сдвинет все следующие
   (сравнить `prototype/data/baths.json` с `select id, name from baths`).
2. Перевыгрузить таблицу и пересобрать остаток:
   ```bash
   curl -sL -o scripts/ebl.xlsx "https://docs.google.com/spreadsheets/d/1lo91bPkR0T4j1Pk3Edp9YtQjrwHt5t8zWWSVq9nNLkY/export?format=xlsx"
   python3 scripts/extract.py
   python3 scripts/seed.py
   supabase db query --linked -f supabase/seed.sql
   curl -X POST https://yeerkfdgmhcmvdqzaoio.supabase.co/functions/v1/recompute
   ```
   `seed.sql` безопасно накатывать повторно: бани и участники не перезаписываются, остаток (`legacy_visits`, `legacy_standings`) обновляется.
3. Сверить таблицу на сайте с таблицей Комиссии (топ и суммы).
4. Проверить `settings.cutover_week` (`select * from settings`) — `seed.sql` ставит его из `CUTOVER_WEEK` в `scripts/seed.py`.

## Участники и Комиссия

- **Назначить в Комиссию:** `supabase db query --linked "update players set is_commission = true where nick = '<ник>'"`.
- **Новый участник лиги:** `insert into players (nick) values ('<ник>')`.
- **Привязка Telegram-аккаунта:**
  - сам участник: входит на сайте, выбирает ник → заявка на «Столе Комиссии» в ленте → Комиссия подтверждает;
  - заранее: `insert into player_accounts (player_id, tg_username) select id, '<username без @>' from players where nick = '<ник>'` —
    при первом входе аккаунт привяжется сам;
  - вручную: `update player_accounts set player_id = (select id from players where nick = '<ник>'), claimed_nick = null where id = '<id аккаунта>'`.
- Посмотреть заявки: `select id, tg_username, tg_name, claimed_nick from player_accounts where player_id is null`.

**Справочник бань** — вкладка «Бани» на сайте, видна только Комиссии: все бани лиги с поиском (название, место, ник),
фильтром по типу, походами в 2026 и всего и тем, кто где был (жирным — в 2026). Тип меняется прямо в строке: таблица
пересчитывается, а бот поправит свои сообщения о походах в эту баню (триггер `baths_notify_changed`).

## Бот

- Добавить в группу: добавить `@eblsu_bot` участником. Режим приватности у бота должен быть выключен (см. [bot.md](bot.md)).
- Перерегистрировать вебхук (после смены токена или секрета):
  ```bash
  WS=$(openssl rand -hex 24)
  supabase secrets set TELEGRAM_WEBHOOK_SECRET="$WS" --project-ref yeerkfdgmhcmvdqzaoio
  curl -s "https://yeerkfdgmhcmvdqzaoio.supabase.co/functions/v1/tg-bot?setup=$WS"
  ```
- **Сменить токен бота** (если утёк): @BotFather → `/revoke` → новый токен. Владелец вписывает его сам — в чат и в код токен не попадает:
  ```bash
  read -s "T?Токен: " && supabase secrets set TELEGRAM_BOT_TOKEN="$T" --project-ref yeerkfdgmhcmvdqzaoio && unset T
  ```
  Затем перерегистрировать вебхук (выше).
- Диагностика: `curl -s "https://yeerkfdgmhcmvdqzaoio.supabase.co/functions/v1/tg-bot?diag=1"`.

**Общий сбор «@eblany»** зовёт тех, кто в `chat_members` (номер аккаунта и имя). Список ОУД (38 человек) залит 28.09 из
Telegram Web скриптом `scripts/seed-chat-members.sh <файл> --prod` (файл с номерами в репозиторий не кладём), дальше бот
пополняет его сам по входам и выходам. Сбор ушёл с «участник» вместо имени — бот поправит сам; вручную:
`curl -X POST 'https://yeerkfdgmhcmvdqzaoio.supabase.co/functions/v1/tg-bot?rollfix=<id>'` (`id` — из `rollcalls`).

**Поправить реакцию бота руками** (например, 🤔 на сообщении, которое разобрали без бота): токен есть только у функции,
поэтому пишем действие в `bot_actions`, бот выполняет его сам (триггер → `tg-bot?actions=1`):
`supabase db query --linked "insert into bot_actions (kind, chat_id, message_id, emoji) values ('react', -1002192445671, <номер>, '👍')"`.
Номер сообщения — из ссылки «Копировать ссылку» (`t.me/c/2192445671/<номер>`). Итог — в `bot_actions.result` (`ok` или ошибка Telegram).
**Опрос в чат от бота** — тем же путём (16.10): `kind = 'poll'`, в `payload` — вопрос, варианты (до 12), `multiple` (несколько
ответов), `anonymous` (по умолчанию да, как в Telegram); номер сообщения с опросом бот запишет в `message_id`:
`supabase db query --linked "insert into bot_actions (kind, chat_id, payload) values ('poll', -1002192445671, '{\"question\": \"…\", \"options\": [\"…\", \"…\"], \"multiple\": true}')"`.

**Сообщение с кнопкой «Отметить поход»** для закрепа в группе (02.11) — тем же путём: `kind = 'button'`, в `payload`
необязательные `text` (текст сообщения), `label` (подпись кнопки, по умолчанию «Отметить поход») и `start` (по умолчанию
`visit`). Кнопка — ссылка `t.me/eblsu_bot?startapp=visit`: открывает ebl.su внутри Telegram, сайт сам входит по данным
Telegram и сразу показывает форму похода. Работает, только если у бота включено главное мини-приложение (владелец, один раз:
@BotFather → Bot Settings → Configure Mini App → `https://ebl.su`); слово «Открыть» в профиле бота ставит Telegram, его не поменять.
`supabase db query --linked "insert into bot_actions (kind, chat_id, payload) values ('button', <чат>, '{\"label\": \"Отметить поход\"}')"`
— потом закрепить сообщение руками.

**Видео от бота в чат лиги** — по просьбе владельца. Подготовь MP4 с быстрым стартом до 20 МиБ.
Загрузи в закрытый бакет под новым именем, например `supabase storage cp clip.mp4 ss:///bot-videos/clip.mp4 --remote --experimental --content-type video/mp4`.
В `bot_actions` укажи `kind = 'video'`, номер из `settings.league_chat` и `payload` вида
`{"file":"clip.mp4","caption":"Поздравляем!"}` (до 1024 символов). Проверь `result`, `message_id` и чат.
При обрыве связи не дублируй отправку, пока не проверишь чат.

**Ответ под походами участника** — `kind = 'reply_to_visit'`, `chat_id` — нужная группа,
в `payload` — `player_id` автора и `text`. Бот отвечает на исходный пост после сохранения каждого похода.
Если автор внёс поход на сайте или в личке, ответ идёт под опубликованной ботом карточкой в группе.
Для отключения поставь `done_at = now()` по id строки. Последний результат — в `result`,
номер последнего отправленного ответа — в `message_id`.

## Радар для просмотра (секретная ссылка)

Все места Радара списком и на карте по категориям, без входа и без действий: страница `prototype/radar.html`,
данные — `radar_view(ключ)`. Места, которые уже есть среди посещённых бань лиги с точной точкой (привязаны к ней или ближе
150 м, как `radarNear` у Комиссии), не показываем (02.11); заведённые из Радара бани без походов — категория «В лиге». Репозиторий открытый, поэтому ключа нет ни в коде, ни в `settings`:
- на бою ключ — строка в `radar_view_keys` (`insert into radar_view_keys (key) values ('<ключ>')`);
- путь страницы — `RADAR_VIEW_PATH=<ключ>` в `~/.config/ebl/keys`; `scripts/deploy.sh` кладёт страницу в хранилище под этим путём.

Сменить ссылку: новая строка в `radar_view_keys` и в `~/.config/ebl/keys`, выкладка, затем удалить старую строку
и объект в хранилище.

## Домен ebl.su

Сайт живёт в Yandex Cloud: облако `cloud-cumulus-511`, каталог `ebl` (владелец — Леха). Переезд с GitHub Pages — 27.09.2026:
GitHub больше суток не выпускал сертификат, а Cloudflare в России тормозят провайдеры.

- **Регистратор** — Reg.ru (там только продление домена). DNS-серверы — `ns1.yandexcloud.net`, `ns2.yandexcloud.net`:
  зона `ebl-su` в Cloud DNS. Посмотреть: `yc dns zone list-records --name ebl-su`.
- **Записи зоны:**
  - `@` ANAME → `ebl.su.website.yandexcloud.net` — сайт в хранилище;
  - `www` CNAME → `www.ebl.su.website.yandexcloud.net` — хранилище `www.ebl.su` перенаправляет на https://ebl.su;
  - `_acme-challenge…` CNAME — проверка Let's Encrypt. **Не удалять:** по ним сертификат продлевается сам;
  - `_github-pages-challenge-alekkan` TXT — подтверждение домена на GitHub.
- **Хранилища** (Object Storage): `ebl.su` — сайт (публичное чтение, хостинг сайта, главная и страница ошибки — `index.html`);
  `www.ebl.su` — только перенаправление. Выкладывает `scripts/deploy.sh`.
- **HTTPS** — сертификат Let's Encrypt `ebl-su` в Certificate Manager на `ebl.su` и `www.ebl.su`, продлевается сам;
  http → https Яндекс перенаправляет сам. Проверить: `yc certificate-manager certificate list`.
- **API для браузера — шлюз `ebl-api`** (Yandex API Gateway, домен `d5dnnk74ilrgsf0r6t22.628pfjdx.apigw.yandexcloud.net`,
  он же `supabaseUrl` в `prototype/config.js`). Прокси ко всему Supabase: REST, Auth, Storage (фото), функции. Зачем: Supabase
  стоит за Cloudflare, а его в России режут мобильные и домашние провайдеры — без VPN сайт висел на «Грею парилку…» (28.09).
  Запасной путь — напрямую (`directUrl`): у части VPN до `*.yandexcloud.net` не достучаться (28.09), и если шлюз не ответил
  за 6 с, сайт идёт в Supabase напрямую (через VPN Cloudflare открыт). Ответ шлюза с ошибкой (503 — Supabase не ответил
  самому шлюзу) — не повод уходить: путь к Яндексу есть, а напрямую без VPN сайт повис бы (08.10). По скорости путь не выбираем: без VPN маленький
  запрос напрямую проходит, а режутся только большие ответы. Бот, pg_cron и функции ходят в Supabase напрямую — это сервер. Спецификация — `infra/api-gateway.yaml`,
  обновить: `yc serverless api-gateway update --name ebl-api --spec infra/api-gateway.yaml`. Ключ сессии в браузере оставлен
  прежним (`authKey` в `config.js`) — при смене адреса никого не разлогинило. Деньги — первые 100 тыс. запросов в месяц бесплатно.
  Таймаут соединения к Supabase — 0,3 с, не больше: из Яндекса попытки соединиться с Cloudflare часто зависают, и шлюз ждёт
  таймаут перед повтором. С прежними 5 с почти каждый запрос шёл 6,5 с, сайт висел на заставке по полминуты (07.10).
  С 0,3 с в плохие минуты запрос через ~4 с падает с 503 (клиент Supabase повторяет GET до трёх раз), поэтому запросов через
  шлюз должно быть как можно меньше: проверку CORS (OPTIONS) шлюз отвечает сам, всё общее для первого экрана — одним запросом
  `rpc/boot_public` (16.10, было семь). Даже в хорошие минуты примерно каждый десятый запрос через шлюз идёт 1–4 с вместо 0,3–0,5
  (замеры с узлов check-host в России, 16.10) — чтение, не ответившее за 0,8 с, сайт дублирует (`viaBest` в `db.js`).
  Проверить: `curl -s -o /dev/null -w '%{time_total}\n' -H 'apikey: <publishable>' <шлюз>/rest/v1/settings?select=key` — должно быть меньше секунды.
- **Деньги** — около 45 ₽ в месяц, почти всё — DNS-зона (0,0592 ₽/час); хранение, запросы и трафик сайта в бесплатных лимитах.
  Первые 60 дней — стартовый грант (с 27.09.2026, то есть **до ~26.11.2026**). ⚠️ **До конца гранта** — консоль → «Биллинг» →
  «Перейти на платную версию», иначе после гранта Яндекс остановит ресурсы и сайт ляжет.
- **Доступ для выкладки** — `yc` (см. [workflow.md](workflow.md#рабочее-место--настроить-один-раз)) и роль `storage.editor`
  на каталог `ebl`. Выдаёт Леха: `yc resource-manager folder add-access-binding ebl --role storage.editor --subject userAccount:<id>`.
- **Откат на GitHub Pages** (если у Яндекса проблемы). Домен ebl.su на GitHub оставлен, и `deploy.sh` при каждой выкладке
  обновляет и резерв. Вернуть сайт на GitHub (без https) — заменить ANAME на A-записи, TTL 5 минут:
  ```bash
  yc dns zone delete-records --name ebl-su --record "@ 300 ANAME ebl.su.website.yandexcloud.net."
  yc dns zone add-records --name ebl-su --record "@ 300 A 185.199.108.153" --record "@ 300 A 185.199.109.153" \
    --record "@ 300 A 185.199.110.153" --record "@ 300 A 185.199.111.153"
  ```
  Вернуть на Яндекс — наоборот.
- **Проверять сайт — снаружи.** На Маке Лехи VPN подменяет ebl.su по имени (ведёт на старый адрес GitHub), поэтому «с моей машины
  не открывается» ничего не значит. Доступность с узлов в России и мира — https://check-host.net (HTTP-проверка ebl.su), DNS —
  `https://dns.google/resolve?name=ebl.su&type=A`. После смены записей зоны часть DNS-серверов помнит старое до суток
  (у Google сбросить кэш: https://developers.google.com/speed/public-dns/cache).
- При смене адреса сайта: `/setdomain` у бота, `SITE_URL` в секретах, `ALLOWED_ORIGINS` (если задан).

## Убрать тестовые данные

> ⚠️ **Только по явным id.** С W39 в журнале настоящие походы с портала — удаление по дате (`posted_at < …`) снесёт их
> вместе с очками. Тестовые походы в боевой базе — id 1–5. Сначала посмотри, что удаляешь.

```bash
supabase db query --linked "select v.id, p.nick, v.posted_at, v.status, v.source from visits v join players p on p.id = v.created_by where v.id in (1, 2, 3, 4, 5)"
supabase db query --linked "delete from visits where id in (1, 2, 3, 4, 5)"
# новые бани без походов — тоже сначала список: среди них может быть настоящая заявка
supabase db query --linked "select id, name, created_at from baths where status = 'pending' and not exists (select 1 from visits v where v.bath_id = baths.id)"
supabase db query --linked "delete from baths where id in (<id тестовых бань из списка>)"
curl -X POST https://yeerkfdgmhcmvdqzaoio.supabase.co/functions/v1/recompute
```

Точки бань, поставленные во время тестов, остаются — они настоящие.

## Резервные копии

**Ночной бэкап в Яндекс** (с 28.09.2026): функция `backup` в 03:30 МСК (pg_cron `ebl-nightly-backup`) выгружает все таблицы
схемы `public` сжатым JSON и копирует аватарки в закрытый бакет `ebl-backups` (каталог `ebl`). Раскладка: `<дата>/public.<таблица>.json.gz`,
`<дата>/manifest.json` (сколько строк, какие миграции применены), `avatars/…`. Копии старше 30 дней бакет удаляет сам (правило
жизненного цикла). Одна копия в сутки: манифест пишется последним, есть манифест за сегодня — функция ничего не делает.
Схема базы — в миграциях (git), поэтому для восстановления хватает данных.

- **Разовая настройка ключа** (владелец): `scripts/setup-backup-key.sh` — сервисный аккаунт `ebl-backup` с доступом только к бакету
  `ebl-backups` (ACL бакета, не роль на каталог — ключом нельзя переписать сайт), статический ключ сразу в секреты Supabase
  (`BACKUP_S3_KEY_ID`, `BACKUP_S3_SECRET`), на экран не выводится.
- **Проверить:** `curl -s https://yeerkfdgmhcmvdqzaoio.supabase.co/functions/v1/backup?dry=1` — какие таблицы и сколько строк;
  список копий — `yc storage s3api list-objects --bucket ebl-backups --delimiter /`.
- **Восстановить:** `scripts/restore-backup.sh <дата>` — в локальную базу (разобрать инцидент, проверить копию);
  `scripts/restore-backup.sh <дата> --prod` — в боевую (спросит подтверждение; сначала схема: новый проект + `supabase db push`).
  Все таблицы очищаются одним `truncate` и заливаются с выключенными триггерами, счётчики id выставляются по данным, ссылки на
  пользователей Supabase Auth обнуляются — участники войдут заново. Полный круг проверяет `tests/test_backend.py`.
- Ручная копия средствами Supabase: `supabase db dump --linked -f backup.sql` (схема) и `supabase db dump --linked --data-only -f data.sql`.

## Страна и регион бань

Бонусы за новый регион и страну (п. 14) движок считает, только если у бани заполнены `country` и `region`. Их берём
**только по точке** — геокодер OpenStreetMap, название приводим к написанию Комиссии. Функциям Supabase он не отвечает
(их адреса у него в блоке, 30.09), поэтому запрос идёт с сервера базы через pg_net (`geo_reverse`/`geo_result`,
адрес геокодера — `settings.nominatim_url`, на стенде — заглушка); по соседним баням не
угадываем (решение Лехи, 30.09). Геокодер не ответил — поля пустые, у Комиссии в уведомлении висит «🌍 Регион бани пока не
определён…», а `ebl-fill-places` спросит снова: через 5 минут, 30 минут, 2 часа, 6 часов и дальше раз в сутки
(`bath_place_tries`). 26–30.09 он отказывал, и у 5 новых бань с точной точкой поля
остались пустыми (Шурик не получил +1 за Кабардино-Балкарию). Вручную:
`curl 'https://yeerkfdgmhcmvdqzaoio.supabase.co/functions/v1/tg-bot?fillplaces=dry'` — что проставится (`&id=<баня>` —
одну), `?fillplaces=1` — записать и пересчитать. Примерные точки (город/область/страна из таблицы Комиссии, у 172 бань нет
региона) не трогаем: регион старых бань меняет прошлые очки — это решение Комиссии.

## Фото из походов

Файлы — в бакете `ebl-photos` в Яндексе, устройство — [photos.md](photos.md). Разовая настройка (владелец облака):
`scripts/setup-photos-bucket.sh` — бакет, сервисный аккаунт с доступом только к нему и ключ в секреты Supabase.
Застряли фото (`select count(*) from visit_photos where visit_id is not null and not ready`) — `photos?sync=all`
покажет ошибки; после 5 попыток строка остаётся с `ready = false`, сбросить: `update visit_photos set tries = 0 where id = …`.

## Локальный стенд

```bash
supabase start
supabase db reset                                   # схема + seed.sql
docker exec supabase_db_ebl psql -U postgres -c "select cron.unschedule(jobname) from cron.job"   # иначе локальный cron дёргает боевые функции
docker exec supabase_db_ebl psql -U postgres -c "update settings set value = '\"http://supabase_kong_ebl:8000/functions/v1\"' where key = 'functions_url'"   # триггер вердикта — на локального бота
cp supabase/functions/.env.example supabase/functions/.env
supabase functions serve --env-file supabase/functions/.env
scripts/check.sh                                    # бэкенд, бот и сайт в Chromium (нужен playwright + его chromium)
```
