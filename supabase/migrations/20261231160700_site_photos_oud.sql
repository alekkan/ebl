-- NULL — фото только для сайта (включая все прежние загрузки и старые вкладки).
-- true — ждёт карточку ОУД, false — уже доступно в ней. Изменять может только сервер.
alter table public.visit_photos add column oud_pending boolean
  check (oud_pending is null or (source = 'site' and ready and visit_id is not null));
create index visit_photos_oud_queue on public.visit_photos(created_at) where oud_pending;
alter table public.bot_posts add column oud_photo_id bigint;

-- Один запрос на поход, даже когда ?done подтверждает десять снимков сразу.
create function public.refresh_oud_photos() returns trigger
language plpgsql security definer set search_path = public as $$
declare
  base text := (select value #>> '{}' from settings where key = 'functions_url');
  vid bigint;
begin
  if base is null then return null; end if;
  for vid in
    select distinct n.visit_id from new_photos n join old_photos o using (id)
    where n.oud_pending is not null and
      ((n.oud_pending and not o.ready) or n.hidden is distinct from o.hidden)
  loop
    perform net.http_post(url := base || '/tg-bot?refresh=' || vid || '&bg=1',
      headers := '{"Content-Type":"application/json"}'::jsonb, body := '{}'::jsonb,
      timeout_milliseconds := 30000);
  end loop;
  return null;
end $$;
create trigger visit_photos_oud after update on public.visit_photos
  referencing old table as old_photos new table as new_photos
  for each statement execute function public.refresh_oud_photos();
