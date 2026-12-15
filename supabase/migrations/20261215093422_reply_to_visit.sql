-- Ответы на походы ждут поста участника, обычные действия бот выполняет сразу.
alter table public.bot_actions drop constraint bot_actions_kind_check;
alter table public.bot_actions add constraint bot_actions_kind_check
  check (kind in ('react', 'poll', 'button', 'reply_to_visit'));

drop trigger bot_actions_notify on public.bot_actions;
create trigger bot_actions_notify after insert on public.bot_actions
for each row when (new.kind <> 'reply_to_visit') execute function public.notify_bot_action();
