\set ON_ERROR_STOP on
begin;
insert into auth.users values
  ('00000000-0000-0000-0000-000000000001'),
  ('00000000-0000-0000-0000-000000000002'),
  ('00000000-0000-0000-0000-000000000003');

set local role authenticated;
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000001';
select public.update_profile('Alice','alice',true);
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000002';
select public.update_profile('Bob','bob',true);
select public.request_contact('00000000-0000-0000-0000-000000000001');
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000001';
select public.respond_contact('00000000-0000-0000-0000-000000000002',true);
select public.send_typing('00000000-0000-0000-0000-000000000002');

reset role;
do $$ begin
  if (select count(*) from realtime.messages where topic='nanochat:00000000-0000-0000-0000-000000000002'
      and event='typing' and private and payload->>'from'='00000000-0000-0000-0000-000000000001') <> 1 then
    raise exception 'typing event missing';
  end if;
end $$;

set local role authenticated;
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000003';
do $$ begin
  begin
    perform public.send_typing('00000000-0000-0000-0000-000000000002');
    raise exception 'non-friend typing allowed';
  exception when others then
    if sqlerrm = 'non-friend typing allowed' then raise; end if;
  end;
end $$;
rollback;
