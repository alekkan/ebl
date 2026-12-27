-- В одной транзакции закрываем декабрь, меняем сезон, записываем новую таблицу
-- и разбивки обоих лет. Только для серверного пересчёта.
create function public.apply_seasons(p_season int, p_archives jsonb, p_standings jsonb, p_points jsonb)
returns void language plpgsql security definer set search_path = public as $$
declare
  previous int;
  old_year int;
  old_rows jsonb;
begin
  perform pg_advisory_xact_lock(hashtext('ebl:recompute'));
  select (value #>> '{}')::int into strict previous from settings where key = 'season';
  if p_season <> extract(year from clock_timestamp() at time zone 'Europe/Moscow') or p_season < previous then
    raise exception 'Сезон сменился, повтори пересчёт';
  end if;
  for old_year in 2026..(p_season - 1) loop
    select a->'standings' into strict old_rows from jsonb_array_elements(p_archives) a
    where (a->>'season')::int = old_year;
    if old_year = 2026 and jsonb_array_length(old_rows) = 0 then raise exception 'Нет итогов 2026'; end if;
    insert into season_archive(season, standings, cup)
    values (old_year, old_rows, case when old_year = 2026 then public.cup_state()::jsonb->'history' end)
    on conflict(season) do update set standings = excluded.standings,
      cup = coalesce(season_archive.cup, excluded.cup);
  end loop;
  if previous < p_season then
    if previous = 2026 then
      insert into settings(key, value) select 'cutover_2026', value from settings where key = 'cutover_week'
      on conflict (key) do nothing;
    end if;
    update settings set value = to_jsonb(p_season) where key = 'season';
    update settings set value = '1' where key = 'cutover_week';
  end if;
  -- recompute_apply бережёт таблицу от пустого расчёта. В январе до первого похода она действительно пуста.
  if p_season > 2026 and p_standings = '[]'::jsonb then delete from standings where true; end if;
  perform public.recompute_apply(p_standings, p_points);
end $$;
revoke all on function public.apply_seasons(int,jsonb,jsonb,jsonb) from public, anon, authenticated;
grant execute on function public.apply_seasons(int,jsonb,jsonb,jsonb) to service_role;

-- Сезон и таблица всегда из одного снимка базы.
create or replace function public.boot_public(apikey text default null) returns json
language sql stable
set search_path = ''
as $$
  select json_build_object(
    'season', (select value from public.settings where key = 'season'),
    'baths', public.baths_all(),
    'counts', public.bath_counts_all(),
    'standings', (select coalesce(json_agg(s order by s.nick), '[]'::json) from public.standings s),
    'reviews', (select coalesce(json_agg(json_build_object('id', r.id, 'bath_id', r.bath_id, 'rating', r.rating, 'text', r.text,
                  'created_at', r.created_at, 'player_id', r.player_id, 'players', case when p.id is null then null else json_build_object('nick', p.nick) end)
                  order by r.id), '[]'::json)
                from public.reviews r left join public.players p on p.id = r.player_id),
    'prices', (select coalesce(json_agg(json_build_object('id', x.id, 'bath_id', x.bath_id, 'price', x.price, 'currency', x.currency,
                 'duration_min', x.duration_min, 'is_weekend', x.is_weekend, 'before_time', x.before_time, 'price_date', x.price_date)
                 order by x.bath_id, x.price_date, x.id), '[]'::json)
               from public.bath_prices x),
    'beer', (select coalesce(json_agg(json_build_object('id', x.id, 'bath_id', x.bath_id, 'price', x.price, 'currency', x.currency, 'price_date', x.price_date)
               order by x.bath_id, x.price_date, x.id), '[]'::json)
             from public.bath_beer_prices x),
    'players', (select coalesce(json_agg(json_build_object('id', p.id, 'nick', p.nick, 'is_commission', p.is_commission, 'photo_url', p.photo_url)
                  order by p.id), '[]'::json)
                from public.players p),
    'cup', public.cup_state(),
    'week_posts', public.week_posts_public(),
    'seasons', (select coalesce(json_agg(a.season order by a.season desc), '[]'::json) from public.season_archive a)
  )
$$;

-- В полночь форма сразу принимает январские заходы, даже пока пересчёт ещё в пути.
create or replace function public.submit_visit(p_bath_id bigint, p_new_bath jsonb, p_bath_type text, p_entered_at timestamptz,
  p_duration_min int, p_companions uuid[], p_player uuid default null, p_durations jsonb default null) returns jsonb
language plpgsql security definer set search_path = public as $$
declare
  v_me uuid := public.me();
  v_author uuid := coalesce(p_player, public.me());
  v_new jsonb := nullif(p_new_bath, 'null'::jsonb);
  v_bath bigint := p_bath_id;
  v_season int := extract(year from now() at time zone 'Europe/Moscow')::int;
  v_visit bigint;
begin
  if v_me is null then raise exception 'Отмечать походы могут участники лиги'; end if;
  if v_author <> v_me and not public.is_commission() then raise exception 'Поход за другого заводит только Комиссия'; end if;
  if not exists (select 1 from players where id = v_author) then raise exception 'Нет такого участника'; end if;
  if (v_bath is null) = (v_new is null) then raise exception 'Укажи баню: из справочника или новую'; end if;
  if p_duration_min is null or p_duration_min < 60 then raise exception 'Поход засчитывается от часа'; end if;
  if p_entered_at is null or p_entered_at > now() + interval '10 minutes' then raise exception 'Время захода ещё не наступило'; end if;
  if extract(year from p_entered_at at time zone 'Europe/Moscow') <> v_season then
    raise exception 'Поход не из сезона %', v_season;
  end if;
  if p_bath_type is not null and p_bath_type not in ('public', 'spa', 'private') then
    raise exception 'Нет такого типа: %', p_bath_type;
  end if;

  if v_new is not null then
    v_bath := public.submit_visit_bath(v_new, v_me);   -- новую баню завёл тот, кто вносит
  elsif not exists (select 1 from baths where id = v_bath and status <> 'rejected') then
    raise exception 'Нет такой бани';
  end if;
  -- тип со слов автора — только пустой, как в suggest_bath_type
  if p_bath_type is not null then
    update baths set type = p_bath_type where id = v_bath and type is null and status <> 'rejected';
  end if;

  insert into visits (bath_id, entered_at, duration_min, created_by, entered_by, source, status)
  values (v_bath, p_entered_at, p_duration_min, v_author, nullif(v_me, v_author), 'site', 'pending')
  returning id into v_visit;
  -- автор всегда в компании; повторы, сам автор и неизвестные id из списка отбрасываются.
  -- Комиссия, которая вносит, в компании — только если сама себя отметила попутчиком
  -- своя длительность попутчика (p_durations: {id участника: минуты}) — только если не как у похода; у автора — длительность похода
  insert into visit_players (visit_id, player_id, duration_min)
  select v_visit, v_author, null::int
  union
  select v_visit, p.id, nullif((p_durations ->> p.id::text)::int, p_duration_min)
  from players p where p.id = any(coalesce(p_companions, '{}')) and p.id <> v_author;

  return jsonb_build_object('visit_id', v_visit, 'bath_id', v_bath);
end $$;

-- Заключительный пост декабря выходит в январе. Даём ленте только сведения
-- из публичной таблицы за эту неделю, без дат походов и реквизитов чата.
create or replace function public.week_posts_public() returns json
language sql stable security definer set search_path = public as $$
  with active as (select (value #>> '{}')::int as y from settings where key = 'season')
  select coalesce(json_agg(
    case when w.season = active.y then json_build_object('week', w.week, 'posted_at', w.posted_at)
      else json_build_object('week', w.week, 'season', w.season, 'posted_at', w.posted_at,
        'rows', (select json_agg(json_build_array(s->>'nick', s->'week_baths'->w.week::text, s->'week_pts'->w.week::text))
                 from season_archive a, jsonb_array_elements(a.standings) s
                 where a.season = w.season and s->'week_baths' ? w.week::text))
    end order by w.season, w.week), '[]'::json)
  from week_posts w cross join active
  where w.season = active.y or (w.season = active.y - 1 and w.season >= 2026
    and extract(year from w.posted_at at time zone 'Europe/Moscow') = active.y)
$$;
