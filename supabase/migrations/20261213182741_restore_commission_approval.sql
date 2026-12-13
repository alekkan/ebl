-- Комиссия снова может засчитать поход, в котором участвовала.
-- Старые записи о попытках остаются в служебном журнале.
drop trigger visits_no_self_approve on public.visits;
drop function public.visits_no_self_approve();
drop function public.compliance_ping(bigint);
drop function public.self_approve_blocked(bigint, uuid);
