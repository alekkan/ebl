-- Видео для объявлений загружает владелец, читает только бот. Публичных ссылок нет.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('bot-videos', 'bot-videos', false, 20971520, array['video/mp4']);

alter table public.bot_actions drop constraint bot_actions_kind_check;
alter table public.bot_actions add constraint bot_actions_kind_check
  check (kind in ('react', 'poll', 'button', 'reply_to_visit', 'video'));
