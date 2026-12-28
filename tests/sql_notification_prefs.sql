\set ON_ERROR_STOP on
begin;
insert into auth.users values ('00000000-0000-0000-0000-000000000001'), ('00000000-0000-0000-0000-000000000002');
set local role authenticated;
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000001';
select public.update_profile('Alice','alice',true);
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000002';
select public.update_profile('Bob','bob',true);
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000001';
do $$ begin
  if (select messages_enabled from public.get_notification_preferences()) is not true then raise exception 'default prefs missing'; end if;
end $$;
select public.update_notification_preferences(false, true, true, true, 22, 6, 180);
do $$ begin
  if (select messages_enabled from public.get_notification_preferences()) is not false then raise exception 'prefs update failed'; end if;
  if (select quiet_end from public.get_notification_preferences()) <> 6 then raise exception 'quiet end failed'; end if;
end $$;
select public.set_conversation_muted('00000000-0000-0000-0000-000000000002', true);
do $$ begin
  if (select count(*) from public.muted_peer_ids()) <> 1 then raise exception 'mute missing'; end if;
end $$;
select public.set_conversation_muted('00000000-0000-0000-0000-000000000002', false);
do $$ begin
  if exists(select 1 from public.muted_peer_ids()) then raise exception 'unmute failed'; end if;
end $$;
rollback;
