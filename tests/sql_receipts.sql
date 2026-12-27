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
select public.send_message('10000000-0000-0000-0000-000000000011',
  '00000000-0000-0000-0000-000000000002','receipt test');
do $$ begin
  if (select count(*) from public.outbox_status() where id='10000000-0000-0000-0000-000000000011') <> 1 then
    raise exception 'sender status missing';
  end if;
end $$;

set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000002';
do $$ begin
  if (select count(*) from public.inbox()) <> 1 then raise exception 'inbox missing'; end if;
  if exists(select 1 from public.outbox_status()) then raise exception 'cross-account outbox leak'; end if;
end $$;
select public.ack_message('10000000-0000-0000-0000-000000000011');
select public.mark_read('00000000-0000-0000-0000-000000000001');

set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000001';
do $$ begin
  if (select read_at from public.outbox_status() where id='10000000-0000-0000-0000-000000000011') is null then
    raise exception 'read receipt missing';
  end if;
  if (select delivered_at from public.outbox_status() where id='10000000-0000-0000-0000-000000000011') is null then
    raise exception 'delivery receipt missing';
  end if;
end $$;

set local role anon;
do $$ begin
  perform public.outbox_status();
  raise exception 'TEST: anon executed outbox_status';
exception when insufficient_privilege then null;
end $$;
rollback;
