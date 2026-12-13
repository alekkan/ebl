-- По просьбе Лехи снимаем роль Комиссии у Женька В.
update public.players
set is_commission = false
where id = '2d8fc582-963c-4c95-89e8-bab3b4d1b841'
  and nick = 'Женёк В'
  and is_commission
returning id, nick, is_commission;
