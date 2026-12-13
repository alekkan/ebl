-- Старые вкладки сайта ещё могут прислать ручное подтверждение.
create function public.visits_long_confirmation_by_bot() returns trigger
language plpgsql set search_path = public as $$
begin
  if auth.role() = 'authenticated' and new.long_ok
     and (tg_op = 'INSERT' or not old.long_ok) then
    raise exception 'Долгую подтверждает бот по ответу участника';
  end if;
  return new;
end $$;

create trigger visits_long_confirmation_by_bot before insert or update of long_ok on public.visits
for each row execute function public.visits_long_confirmation_by_bot();
