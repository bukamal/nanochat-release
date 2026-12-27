\set ON_ERROR_STOP on
begin;
insert into auth.users values
  ('00000000-0000-0000-0000-000000000001'),
  ('00000000-0000-0000-0000-000000000002'),
  ('00000000-0000-0000-0000-000000000003');

set local role authenticated;
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000001';
select public.update_profile('Alice','alice',true);
select public.find_trip('العربية','سفر');
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000002';
select public.update_profile('Bob','bob',true);
select public.find_trip('العربية','');
do $$ begin
  if not exists(select 1 from public.contact_list() where id='00000000-0000-0000-0000-000000000001' and status='accepted') then
    raise exception 'trip match did not create friendship';
  end if;
end $$;
select public.find_trip('الإنجليزية','');
select public.find_trip('الإنجليزية','');
do $$ begin
  if exists(select 1 from public.contact_list() where id='00000000-0000-0000-0000-000000000002') then
    raise exception 'self match';
  end if;
end $$;
select public.cancel_trip();
select public.block_user('00000000-0000-0000-0000-000000000001');
do $$ begin
  if not exists(select 1 from public.blocked_users() where id='00000000-0000-0000-0000-000000000001') then
    raise exception 'blocked user missing';
  end if;
end $$;
select public.unblock_user('00000000-0000-0000-0000-000000000001');
do $$ begin
  if exists(select 1 from public.blocked_users()) then raise exception 'unblock failed'; end if;
end $$;
select public.remove_contact('00000000-0000-0000-0000-000000000001');
do $$ begin
  if exists(select 1 from public.contact_list()) then raise exception 'friend not removed'; end if;
end $$;

reset role;
do $$ begin
  if exists(select 1 from public.trip_waiters) then raise exception 'waiters not cleaned after match/cancel'; end if;
end $$;
insert into public.trip_waiters(user_id, language, interest, expires_at)
  values ('00000000-0000-0000-0000-000000000003','العربية','', now()-interval '1 minute');
set local role service_role;
select public.cleanup_expired();
reset role;
do $$ begin
  if exists(select 1 from public.trip_waiters) then raise exception 'expired trip waiter survived cleanup'; end if;
end $$;

set local role anon;
do $$ begin
  perform public.find_trip('العربية','');
  raise exception 'TEST: anon executed find_trip';
exception when insufficient_privilege then null;
end $$;
rollback;
