\set ON_ERROR_STOP on
begin;
insert into auth.users values
  ('00000000-0000-0000-0000-000000000001'),
  ('00000000-0000-0000-0000-000000000002');

set local role authenticated;
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000001';
select public.update_profile('Alice','alice',true);
select public.register_device_token('test-device-token-1234567890', 'android');
select public.register_device_token('test-device-token-1234567890', 'android');
do $$ begin
  if (select count(*) from public.device_tokens) <> 0 then
    raise exception 'authenticated read device tokens';
  end if;
exception when insufficient_privilege then null;
end $$;

set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000002';
select public.update_profile('Bob','bob',true);
select public.request_contact('00000000-0000-0000-0000-000000000001');
reset role;
do $$ begin
  if (select count(*) from public.notification_events where user_id='00000000-0000-0000-0000-000000000001' and kind='contact') <> 1 then
    raise exception 'contact push event missing';
  end if;
end $$;

set local role authenticated;
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000001';
select public.respond_contact('00000000-0000-0000-0000-000000000002', true);
select public.send_message('10000000-0000-0000-0000-000000000031',
  '00000000-0000-0000-0000-000000000002', 'push test');
reset role;
do $$ begin
  if (select count(*) from public.notification_events where user_id='00000000-0000-0000-0000-000000000002' and kind='message') <> 1 then
    raise exception 'message push event missing';
  end if;
end $$;

set local role authenticated;
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000001';
select public.unregister_device_token('test-device-token-1234567890');
reset role;
do $$ begin
  if exists(select 1 from public.device_tokens where token='test-device-token-1234567890') then
    raise exception 'device token not removed';
  end if;
end $$;
rollback;
