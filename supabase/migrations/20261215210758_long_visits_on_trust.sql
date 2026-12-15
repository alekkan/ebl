-- С четвёртого тура долгая снова на доверии в обоих зачётах. Закрытые туры считаются по прежнему правилу.
update public.settings
set value = jsonb_set(value, '{to}', '"2026-12-13T23:00:00+03:00"')
where key = 'long_confirm'
  and value->>'from' = '2026-11-23T00:00:00+03:00'
  and (value->>'to')::timestamptz > '2026-12-13T23:00:00+03:00'::timestamptz;
