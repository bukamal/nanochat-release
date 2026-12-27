\set ON_ERROR_STOP on
begin;
insert into auth.users values
  ('00000000-0000-0000-0000-000000000001'),
  ('00000000-0000-0000-0000-000000000002');

set local role authenticated;
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000001';
select public.update_profile('Alice','alice',true);
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000002';
select public.update_profile('Bob','bob',true);
select public.request_contact('00000000-0000-0000-0000-000000000001');
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000001';
select public.respond_contact('00000000-0000-0000-0000-000000000002',true);
select public.send_message('10000000-0000-0000-0000-000000000021',
  '00000000-0000-0000-0000-000000000002','realtime test');

reset role;
do $$ begin
  if (select count(*) from realtime.messages where topic='nanochat:00000000-0000-0000-0000-000000000002'
      and event='new_message' and private) <> 1 then
    raise exception 'realtime broadcast missing';
  end if;
  if (select payload->>'id' from realtime.messages where topic='nanochat:00000000-0000-0000-0000-000000000002'
      and event='new_message') <> '10000000-0000-0000-0000-000000000021' then
    raise exception 'realtime payload missing';
  end if;
end $$;

set local role authenticated;
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000002';
set local realtime.topic='nanochat:00000000-0000-0000-0000-000000000002';
do $$ begin
  if (select count(*) from realtime.messages) <> 1 then raise exception 'recipient cannot read own topic'; end if;
end $$;
set local realtime.topic='nanochat:00000000-0000-0000-0000-000000000001';
do $$ begin
  if exists(select 1 from realtime.messages) then raise exception 'cross-topic realtime leak'; end if;
end $$;
rollback;
